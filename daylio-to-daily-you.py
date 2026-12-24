import argparse
import csv
import datetime
import functools
import html
import json
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path, PurePosixPath

# Daylio mood names (lowercase) to Daily You moods, 1 (worst) to 5 (best).
# Configure this to match your Daylio mood names.
MOODS = {
    'rad': 5,
    'good': 4,
    'meh': 3,
    'bad': 2,
    'awful': 1,
}

OUTPUT_FOLDER = Path('output')
DOCUMENT_NAME = 'daily_you_export.json'
REQUIRED_COLUMNS = ('full_date', 'time', 'mood', 'activities', 'note_title', 'note')

PHOTO_NAME = re.compile(r'photo_(\d{4})_(\d{2})_(\d{2})')
# Daily You removes these from tag names.
BANNED_TAG_CHARACTERS = re.compile(r'''[\\/"`#\[\]{},:]''')


def tag_name(text):
    return ' '.join(BANNED_TAG_CHARACTERS.sub('', text).split())


def parse_time(date, time):
    # Daylio writes 24 or 12 hour times depending on the phone's settings.
    normalized = ' '.join(time.split()).upper().replace('A.M.', 'AM').replace('P.M.', 'PM')
    for time_format in ('%H:%M', '%I:%M %p', '%I:%M%p'):
        try:
            return datetime.datetime.strptime(f'{date} {normalized}', f'%Y-%m-%d {time_format}')
        except ValueError:
            pass
    sys.exit(f'Error: cannot read the date and time "{date} {time}"')


def parse_scale(item):
    """Read one scale such as "Pain: Mild 2/5", "Weight: 72,5" or "Sleep: 7:30"."""
    name, _, text = item.partition(':')
    text = text.strip()
    if duration := re.fullmatch(r'(\d+):([0-5]\d)', text):
        value = round(int(duration[1]) + int(duration[2]) / 60, 2)
    elif number := (re.fullmatch(r'(-?\d+(?:[.,]\d+)?)', text)
                    or re.search(r'(-?\d+(?:[.,]\d+)?)\s*/\s*\d+', text)):
        value = float(number[1].replace(',', '.'))
    else:
        return None
    return tag_name(name), int(value) if value == int(value) else value


def to_markdown(note):
    """Convert the HTML that Daylio stores in notes."""
    for pattern, replacement in (
        (r'\r\n?', '\n'),
        (r'<br\s*/?>', '\n'),
        (r'<li\b[^>]*>', '\n- '),
        (r'</?(?:b|strong)\b[^>]*>', '**'),
        (r'</?(?:i|em)\b[^>]*>', '*'),
        (r'<(?:div|p)\b[^>]*>', '\n'),
        (r'</(?:ul|ol)>', '\n\n'),
        (r'</?(?:div|p|ul|ol|li|span|font|u)\b[^>]*>', ''),
    ):
        note = re.sub(pattern, replacement, note, flags=re.IGNORECASE)
    note = html.unescape(note).replace('\xa0', ' ')
    return re.sub(r'\n{3,}', '\n\n', note).strip()


def read_rows(path):
    if not path.is_file():
        sys.exit(f'Error: file {path} does not exist')
    with path.open(encoding='utf-8-sig', newline='') as csv_file:
        reader = csv.DictReader(csv_file)
        missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            sys.exit(f'Error: {path} is not a Daylio CSV export, missing columns: {", ".join(missing)}')
        return list(reader)


def convert_rows(rows):
    """Return entries oldest first, the tag definitions and any warnings."""
    tags = {}
    unknown_moods = set()
    unread_scales = set()

    def add_tag(entry_tags, name, tag_type, value=None):
        if not name:
            return
        key = (tag_type, name.lower())
        tags.setdefault(key, {
            'name': name,
            'type': tag_type,
            'category': None,
            'color': None,
            'icon': None,
            'iconType': 'character',
        })
        entry_tags.setdefault(key, {'name': tags[key]['name'], 'type': tag_type, 'value': value})

    # Daylio lists the newest entry first.
    timed_rows = [(parse_time(row['full_date'], row['time']), row) for row in reversed(rows)]
    timed_rows.sort(key=lambda timed: timed[0])

    entries = []
    used_times = set()
    for created, row in timed_rows:
        # Daily You skips entries that share a creation time.
        while created in used_times:
            created += datetime.timedelta(seconds=1)
        used_times.add(created)

        mood_name = row['mood'].strip()
        mood = MOODS.get(mood_name.lower())
        if mood_name and mood is None:
            unknown_moods.add(mood_name)

        entry_tags = {}
        for activity in row['activities'].split('|'):
            add_tag(entry_tags, tag_name(activity), 'label')
        for item in (row.get('scales') or '').split('|'):
            if not item.strip():
                continue
            if scale := parse_scale(item):
                add_tag(entry_tags, scale[0], 'tracker', scale[1])
            else:
                unread_scales.add(item.strip())

        title = to_markdown(row['note_title'])
        note = to_markdown(row['note'])
        entries.append({
            'text': '\n\n'.join(part for part in (f'# {title}' if title else '', note) if part),
            'mood': mood,
            'timeCreate': created.isoformat(),
            'timeModified': created.isoformat(),
            'tags': list(entry_tags.values()),
            'attachments': [],
        })

    warnings = []
    if unknown_moods:
        warnings.append('These moods are not in MOODS and were imported as no mood: '
                        + ', '.join(sorted(unknown_moods)))
    if unread_scales:
        warnings.append('These scale values have no number and were skipped: '
                        + ', '.join(sorted(unread_scales)))
    return entries, list(tags.values()), warnings


def list_photos(source):
    """Return (file name, function returning its bytes) for a photo export zip or folder."""
    if source.is_dir():
        return [(path.name, path.read_bytes) for path in source.rglob('*') if path.is_file()]
    if source.is_file() and zipfile.is_zipfile(source):
        archive = zipfile.ZipFile(source)
        return [(PurePosixPath(info.filename).name, functools.partial(archive.read, info))
                for info in archive.infolist() if not info.is_dir()]
    sys.exit(f'Error: {source} is not a folder or zip file')


def attach_photos(entries, photos):
    """Add attachments to entries, returning the files to bundle and any warnings."""
    entries_by_date = defaultdict(list)
    for entry in entries:
        entries_by_date[entry['timeCreate'][:10]].append(entry)

    photos_by_date = defaultdict(list)
    unmatched = []
    for name, read in sorted(photos, key=lambda photo: photo[0]):
        match = PHOTO_NAME.match(name)
        date = '-'.join(match.groups()) if match else None
        if date in entries_by_date:
            photos_by_date[date].append((name, read))
        else:
            unmatched.append(name)

    files = {}
    shared_dates = []
    for date, day_photos in sorted(photos_by_date.items()):
        # Photo names only carry a date, so they all go to the day's first entry.
        entry = entries_by_date[date][0]
        if len(entries_by_date[date]) > 1:
            shared_dates.append(date)
        for index, (name, read) in enumerate(day_photos):
            path = f'Images/{date}_{index}{PurePosixPath(name).suffix.lower() or ".jpg"}'
            files[path] = read
            entry['attachments'].append({
                'type': 'image',
                'path': path,
                # The highest rank is shown first.
                'rank': len(day_photos) - 1 - index,
                'timeCreate': entry['timeCreate'],
            })

    warnings = []
    if shared_dates:
        warnings.append('Photos were added to the first entry of these days with several entries: '
                        + ', '.join(shared_dates))
    if unmatched:
        warnings.append(f'{len(unmatched)} photo(s) match no entry date and were skipped: '
                        + ', '.join(unmatched))
    return files, warnings


def main():
    parser = argparse.ArgumentParser(description='Convert Daylio entries to Daily You.')
    parser.add_argument('csv', type=Path, help='Daylio CSV export')
    parser.add_argument('--images', type=Path, help='Daylio photo export (zip file or folder)')
    args = parser.parse_args()

    entries, tags, warnings = convert_rows(read_rows(args.csv))
    files = {}
    if args.images:
        files, photo_warnings = attach_photos(entries, list_photos(args.images))
        warnings += photo_warnings

    document = json.dumps({
        'format': 'daily-you',
        'version': 2,
        'categories': [],
        'tags': tags,
        'entries': entries,
    }, indent=2, ensure_ascii=False)

    OUTPUT_FOLDER.mkdir(exist_ok=True)
    if args.images:
        output_path = OUTPUT_FOLDER / 'daily_you_import.zip'
        with zipfile.ZipFile(output_path, 'w') as bundle:
            bundle.writestr(DOCUMENT_NAME, document, compress_type=zipfile.ZIP_DEFLATED)
            for path, read in files.items():
                bundle.writestr(path, read())
    else:
        output_path = OUTPUT_FOLDER / 'daily_you_import.json'
        output_path.write_text(document, encoding='utf-8')

    for warning in warnings:
        print(f'Warning: {warning}', file=sys.stderr)
    trackers = sum(tag['type'] == 'tracker' for tag in tags)
    print(f'Wrote {len(entries)} entries, {len(tags) - trackers} tags, {trackers} trackers '
          f'and {len(files)} photos to {output_path}')


if __name__ == '__main__':
    main()
