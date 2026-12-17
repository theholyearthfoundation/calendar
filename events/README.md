# Events: one file each

`events/<year>/<first day>-<words>.md`, for example `events/2026/2026-12-20-sunday-gathering.md`. The front matter
says when and where; the Markdown below it is the event's longer text. The fields, and what the build refuses, are
in [`../SCHEMA.md`](../SCHEMA.md). Never reuse a `uid`. An event that ends for good moves to `events/retired/`
(`git mv`): the build skips that folder, and the history stays.
