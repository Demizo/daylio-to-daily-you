# Daylio to Daily You Converter
Convert a Daylio CSV export, and optionally its photos, into a single file that Daily You can import.

**NOTE**: If you have a Daylio backup (`.daylio`) file, Daily You can import it directly and keeps your activity groups and the exact entry for each photo. Use this converter if you only have a CSV export.

## Instructions
### Export from Daylio
1. In Daylio, go to `More > Edit Moods`
2. Change the mood names to their default values if they aren't already: rad, good, meh, bad, awful
3. Exit the `Edit Moods` page and go to `Export Entries`
4. Select `CSV (table)` and save the CSV
5. Optionally, select `Export Photos` and save the photos `.zip` file

NOTE: Daily You has 5 moods. Entries with any other mood are imported with no mood, and the script lists those mood names. To map them instead, add them to `MOODS` at the top of `daylio-to-daily-you.py`.

### Convert
6. Clone this repo. The script needs Python 3.8 or newer and nothing else
7. Open a terminal in the repo and run:

```
python3 daylio-to-daily-you.py "path_to_daylio_csv" --images "path_to_photos_zip"
```

This writes `output/daily_you_import.zip`. `--images` also accepts a folder of extracted photos. Without `--images`, the script writes `output/daily_you_import.json`.

### Import to Daily You
8. In Daily You, go to `Settings > Backup & Restore > Import From Another App`
9. Select `Daily You (JSON)`
10. Select the file generated in the previous step

## Limitations
- Daylio names exported photos by the date they were added, not the date of the entry. A photo added a day late lands on the next day's entry, or is skipped if that day has no entry. The script lists skipped photos.
- Photo names don't say which entry of a day they belong to, so they go to that day's first entry. The script lists the affected days.
- The CSV export has no activity groups, so tags and trackers are imported without categories.
