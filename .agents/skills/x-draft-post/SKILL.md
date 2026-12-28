---
name: x-draft-post
description: Turn user input into a draft X post saved as a local artifact.
---

# Write an X post

Run all repository Python scripts from the repository root with the local
`.venv/bin/python`, never system Python.

Create a draft from the user's topic, audience, tone, and constraints, using the
current repository as context when relevant.

Write the post in English only. The complete post must be at most 260
characters, including hashtags, spaces, punctuation, and line breaks. Count
and verify the final text before saving it.

1. Derive a short topic folder name and a URL-safe post slug.
2. Create `artifacts/{topic}/{post-slug}/`.
3. Save the ready-to-publish text in `post.md`.
4. Use `state.yml` with these fields:

```yaml
posted: false
url: null
postedAt: null
wroteAt: <ISO-8601 UTC timestamp>
modifiedAt: <ISO-8601 UTC timestamp>
```

If supporting media or longer source material is useful, save it inside the same
artifact directory.

Ask whether the user wants screenshots, a video, or no media. For a post,
choose either up to four screenshots or one video; X cannot combine a video
with other attachments. Ask for the URLs and pages to capture, or use the URLs
and page details already provided in the current chat. If the targets are
unclear or missing, ask for clarification.

Use the skill's Playwright screenshot script to open a browser and capture at
most four screenshots of the requested pages. Before launching the browser,
use `ask_user` to let the user choose a screenshot size:

- Landscape: 1920 x 1080 (16:9, default)
- Landscape: 1200 x 675 (16:9)
- Square: 1200 x 1200 (1:1)
- Portrait: 1080 x 1350 (4:5)
- Portrait: 1080 x 1920 (9:16)
- Custom width and height in pixels

If custom is selected without dimensions, ask for them using `ask_user`. Use
positive integer dimensions and apply the chosen size to all screenshots unless
the user requests otherwise. If the user declines to choose, use the default;
if they cancel, abort. Pass the selected width and height to the script. Run it
from the repository root with the repository-local `.venv/bin/python`:

```bash
.venv/bin/python .agents/skills/x-draft-post/scripts/capture_snapshot.py \
  --url <URL> \
  --output <artifact-directory>/<snapshot-name>.png \
  --width <selected-width> \
  --height <selected-height> \
  --wait-for-file <new-absolute-path>
```

Run the script in the background. It always opens a visible browser and prints
`Page ready; waiting for capture confirmation` when the user can interact with
the page. Immediately use `ask_user` to ask **Ready to capture?** with **Yes**
and **No** choices. On Yes, create the signal file only if the script is still
running. On No, decline, or cancellation, stop the script without capturing.
The wait times out after 5 minutes; a timeout never takes a screenshot. If the
script has already timed out, report that rather than creating a signal file or
claiming a capture. Wait for the process to finish and remove the signal file.

The script captures the selected viewport at device scale factor 1 and saves a
PNG. Capture multiple targets by invoking the script and requesting confirmation
once per target. Inspect each image for a rendered page and verify its pixel
dimensions before presenting it; do not resize a misconfigured capture to conceal
an incorrect viewport or scale factor. If a page cannot be captured, tell the
user rather than claiming success.

For a video, use the recording script from the repository root. FFmpeg and
ffprobe must be installed and available on PATH:

```bash
.venv/bin/python .agents/skills/x-draft-post/scripts/capture_video.py \
  --url <URL> \
  --output <artifact-directory>/<video-name>.mp4 \
  --start-file <new-absolute-path> \
  --stop-file <new-absolute-path>
```

Run the script in the background and wait for its `Page ready; waiting for
start` message. Let the user prepare the page, then use `ask_user` to request
explicit permission to start. Only after they confirm, create the start file.
If they decline or cancel, stop the script without recording.

After the script reports `Recording`, immediately use `ask_user` to offer an
`End!` choice. When selected, create the stop file if the script is still
running. Recording also stops automatically after 30 seconds, even if the user
has not answered. Wait for the script to finish and remove both signal files.

The output is a silent H.264 MP4 at 1280 x 720 by default. `--seconds` accepts
1 to 30, and `--width` and `--height` accept even dimensions. Verify the video
is playable, shows the intended page and is no longer than 30 seconds; report
capture or conversion errors rather than claiming success.

Keep `post.md` as the exact text that will be published.
