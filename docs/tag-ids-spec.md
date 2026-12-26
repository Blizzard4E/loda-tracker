# Addition: tag IDs and migration

Replaces "tags are names" in connectors-spec.md wherever the two differ.

TAGS GET REAL IDs
- Each tag becomes a record: UUID (uuid4), name, colour. Orders store tag IDs, not names. Suggested file: tags.json in the data folder. Today names are stored in orders.json, in settings.json tag_colors, and in settings.json filter.tag; look for any other use.
- The desktop UI looks the same: people still type and see names. Typing an existing name reuses its tag, a new name makes a new ID.
- Add a simple tag rename. The ID stays, so every order and share link follows it. Refuse a name another tag already has.

MIGRATION (installing over an existing 1.0.x)
- Runs by itself when the new version first starts, before anything reads orders. The app and the separate --run-check process can both start first, so take a lock and make it safe to run twice.
- Copy orders.json and settings.json to a dated backup beside them first. Write atomically. Write tags.json before orders.json and reuse its IDs by name, so a crash halfway just continues next time.
- Lose nothing: every order, name, tag, colour, the saved filter, settings, login.bin, latest.json and run history stay. Names differing only in upper/lower case are separate tags today, so keep them separate.
- If a file can't be read or migration fails: change nothing, keep the originals, and show a clear message. Never start with an empty list over the user's data.
- A new install with no data just starts with the new format. Keep a data version number so this can be detected.

SHARING
- loda_shares and loda_items store tag IDs. get_share returns only the names and colours of the tags that link allows, never tag IDs or anything about other tags.
- The URL keeps its own random link ID, not the tag ID, so one link can be turned off without changing the tag.
- The Neon backup includes the tags. Restore must accept it and keep the IDs, so existing links still work on a new PC.

TESTS TO ADD
- Migrate a sample 1.0.3 data folder: same orders, names, tags, colours and filter afterwards; backup exists; running twice changes nothing; crash between the two writes recovers; damaged orders.json is left untouched; names differing by case stay separate.
- Renaming a tag keeps its share link working and shows the new name.

UI draft: include tag rename in the mock-ups.
