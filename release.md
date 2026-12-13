# Release — 2026.12.12

Small one: a single fix since the 2026.12.09 tag. The developer-facing
details are in `changes.md` if you want them.

## HLS: short segments no longer get the wrong extension

The Ex HLS downloader validates each segment after downloading and renames it
to whatever FFprobe thinks it really is. Short MPEG-TS segments were the
exception: FFprobe would call them raw AAC, the segment got renamed to `.aac`,
and the rewritten playlist ended up pointing at something that wasn't AAC.
Now, when the probe says AAC, the payload is checked for MPEG-TS packet sync
bytes at 188-byte boundaries (after stripping any PNG prefix), and if they
match the segment is kept as `.ts`. Covered by regression tests, with and
without the PNG prefix, and verified on a server with the affected stream.
