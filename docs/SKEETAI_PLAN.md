# SkeetAI form review: architecture review and implementation plan

Reviewed against `SkeetAI_Form_Analyzer_Standalone.md` (with its three concept images) and `SkeetAI_Personal_Project.md`. `VIDEO_REVIEW_SPEC.md` remains the detailed behavior spec. This plan is how the two fit together and what gets built next. Personal project: function, accuracy, local processing, and maintainability come first.

## 1. Decisions where the specs disagree

| Topic | SkeetAI documents | Decision for this project | Why |
|---|---|---|---|
| Pose on shooting footage | Pose only on separate, equipment-free exercise recordings. No grading of shooting form. | **Keep pose analysis on armed shooting clips**, compared with the Elliott reference. Add the exercise lab as a separate, extra mode. | Grant decided this explicitly: all clips are armed, and comparing his form with Elliott's is the point of the feature. |
| Coaching output | No technique corrections. | **Observations with evidence, plus a suggested drill.** Each item shows the numbers it rests on and a side-by-side view, and is worded as a difference from the reference, not a verdict. Gun and target tracking stay out of scope. | Grant needs to know what to work on. Showing the evidence keeps every suggestion checkable. |
| Frontend | React + TypeScript + Vite. | **Keep vanilla ES modules with no build step**, split into smaller modules (section 3). | Everything works today with no toolchain. A rewrite would cost weeks and add nothing for one user. |
| Migrations | Alembic. | **Versioned migration list using `PRAGMA user_version`**, replacing today's ad-hoc `ALTER TABLE` checks. | Same safety, no new dependency. |
| Timestamps | Milliseconds. | **Microseconds** from the decoded presentation times (already built). | Frame-accurate at 240 fps and variable frame rate. |
| Dashboard, scores, journal | Part of the SkeetAI MVP. | **Already exist elsewhere in Skeet Tracker** (Log, Results, Readiness). Link to them instead of duplicating. | One source of truth. |

Adopted from the SkeetAI documents:
- Done: SHA-256 duplicate detection, quality flags, keyboard shortcuts, stills.
- Planned: clip editor and export, ghost overlay with opacity, multi-camera groups, voice notes, searchable notes, review-sheet export, processing jobs with retry, backup and restore, and the exercise lab.

## 2. Architecture as built, and the improvements

```mermaid
flowchart LR
  subgraph Browser
    UI[video-review.js<br>player, timeline, library] --> M[review-motion.js<br>panel, scorecard, focus]
    M --> PE[pose-extract.js<br>MediaPipe heavy, vendored]
    M --> PA[pose-data / pose-angles / pose-match<br>3D body frame, measures, composites]
    M --> AV[review-avatar.js<br>three.js 3D figure]
  end
  UI <--> API[FastAPI video_review.py]
  API --> DB[(SQLite: reviews, analyses,<br>landmarks, corrections, references)]
  API --> FS[(originals, playback copies)]
  API --> FF[ffmpeg: frame index, shots,<br>quality, playback copy]
```

These are the strengths to keep:
- Originals are never modified.
- Frame timestamps come from decoding.
- Pose runs locally, in the browser, and is stored once.
- Analyses are versioned, and corrections survive re-analysis.
- Reference versions are immutable.
- Every measure says why it is missing instead of guessing.

Improvements, in priority order:

1. **Split the large files.**
   - `video_review.py` (about 1,200 lines) becomes a package `video/` with these modules:
     - `routes.py`
     - `media.py` (ffmpeg: index, shots, quality, copies, exports)
     - `store.py` (SQL)
     - `models.py` (pydantic)
     - `references.py`
     - `jobs.py`
   - `video-review.js` (about 1,700 lines) becomes these modules:
     - `review-player.js`
     - `review-timeline.js`
     - `review-compare.js`
     - `review-library.js`
     - `review-notes.js`
2. **Persistent jobs table** for indexing, quality, shots, copies, and exports. Fields: `id, review_id, kind, status, attempts, error, progress, created_at, updated_at`. One local worker thread. Interrupted jobs are re-queued at startup. This replaces `BackgroundTasks` and the "pending for too long" heuristic.
3. **Media metadata row** for each original: codec, rotation, time base, nominal and measured fps, duration, and whether a variable frame rate was detected. Today these are partly inferred on each request.
4. **Versioned migrations** using `PRAGMA user_version`, with a test that upgrades a v0 fixture database.
5. **Measure registry.** Measures (`pose-angles.js`), checks (`review-focus.js`), and tolerances live in one table-driven place, so adding a measure means editing a single list. It is mostly there; the scorecard and the focus areas should both read the same registry.
6. **Golden-file tests for pose math.** Freeze a few real analyses as fixtures and assert key-position values within small tolerances, so refactors can't silently change results.
7. **Browser smoke test** (headless Chrome, as used during development) checked into `tests/e2e/`. It opens a clip, analyzes it from a cached analysis, and checks the scorecard, focus areas, 3D view, and side-by-side.

## 3. Target repository layout

```text
Shooting-tracker/
  src/skeet_tracker/
    video/                    # new package (from video_review.py)
      __init__.py             # create_video_router
      routes.py  models.py  store.py  media.py  references.py  jobs.py  migrations.py
    static/
      video-review.js         # shell: wiring only
      review-player.js  review-timeline.js  review-compare.js  review-library.js  review-notes.js
      review-motion.js        # movement panel
      review-focus.js         # what to work on
      review-draw.js          # line and angle tools, stills
      review-avatar.js        # 3D figure
      pose-extract.js  pose-data.js  pose-angles.js  pose-match.js  pose-metrics.js  pose-overlay.js
      exercise-lab.js         # M13
      vendor/                 # MediaPipe, three.js (local, versioned in VERSIONS.txt)
  tests/
    test_video_*.py           # API, media, migrations, jobs
    js/*.test.mjs             # pure pose math, focus checks, sync
    fixtures/                 # small synthetic clips, frozen analyses
    e2e/smoke.py              # headless browser run
  docs/
    SKEETAI_PLAN.md  VIDEO_REVIEW_SPEC.md  pose-accuracy.md
  skeet.db, skeet.db.video-reviews/   # local data, never committed
```

## 4. Milestones

M1–M5 and the scorecard are done (see `VIDEO_REVIEW_SPEC.md`, "Current implementation"). Every new milestone keeps all existing tests passing.

| # | Milestone | Depends on | What it delivers | Acceptance criteria |
|---|---|---|---|---|
| M7 | **Practice loop** (built 2026-12-09) | M5 | **What to work on**: the largest gaps against the reference's range, each with evidence, why it matters, a drill, **Jump to the moment**, and **Show me next to Elliott** (both clips at the same phase). 3D angle buttons and legend. | On `IMG_8985` against the high-pair composite, the panel lists the head still settling at Shot 1 and the short mount. Show me opens the two clips at Shot 1 within one frame. |
| M8 | **Refactor and reliability** | — | Section 2, items 1–4: package split, jobs table, metadata row, migrations. | The same tests pass. Kill the server mid-index, restart, and the job completes. A v0 database upgrades. |
| M9 | **Clips and export** | M8 jobs | In and out clips saved per review. Export a clip (exact cut, with re-encoding at frame boundaries). **Review sheet** export: an HTML file (printable to PDF) with stills at Setup, Mount, Shot 1, and Shot 2, beside Elliott's, plus the scorecard, focus areas, and notes. | The exported clip's first and last frames match the chosen times to within one frame. The review sheet opens offline with all images embedded. |
| M10 | **Ghost overlay** | M5 | Elliott's video laid over yours at adjustable opacity. It is aligned in time by phase marks and scaled and positioned by hip center and body height from both pose tracks. | With the same clip used twice, the ghost lines up exactly. With `IMG_1392` over `IMG_8985`, the hips coincide at Shot 1, and the opacity slider changes only the display. |
| M11 | **Many takes and consistency** | M8 | Analyze every clip of a session in one go. A **consistency view**: your spread for each measure against Elliott's spread, like Mantis X's aggregate. A trend chart for each measure across dates. A station and pair filter. | With 5 or more analyzed takes, each measure shows a mean and spread. The trend points match the saved key positions. |
| M12 | **Multi-camera groups** | M8, M11 | Group two or more recordings of one take. Synchronize them automatically by cross-correlating the gunshot sounds (onsets accurate to about 1 ms), then adjust by hand. | Two phones filming the same doubles stay synchronized to within one frame from the audio alone. |
| M13 | **Measured 3D (M6)** | M12 | Calibrate each camera from the shooter (known height and limb lengths) or a checkerboard, triangulate the 2D landmarks, and report measured angles. | With a two-camera recording, triangulated limb lengths stay within 3% across the take, and angles agree with the single-view estimate within the stated error. |
| M14 | **Voice and searchable notes** | M8 | Record a voice note at a moment and transcribe it locally (whisper.cpp, optional). Edit the transcript. Search all notes and transcripts, with results linking to the clip and time. | A dictated note shows up in search and opens at its time. With transcription off, the audio is still saved. |
| M15 | **Exercise lab** (from the SkeetAI document) | M8 | A separate recording kind for equipment-free mobility tests relevant to skeet: standing trunk rotation each way, hip internal and external rotation, single-leg balance, and a shoulder-mount range check. Its results feed Readiness, not the shooting scorecard. | Shooting clips are refused in the lab. Rotation tests report degrees each way with confidence, and missing landmarks stay missing. |
| M16 | **Accuracy validation** | — | Hand-label 50 frames across clips (the correction tool already records labels). Report per-joint error, and test–retest of each measure on repeated takes. Set each measure's tolerance from its measured noise. Publish the results in `docs/pose-accuracy.md`. | Each measure shows its noise. A tolerance is never smaller than twice the measure's own noise. |
| M17 | **Backup and restore** | M8 | Back up the database and media to a folder or external drive with a manifest of hashes. Restore into an empty install. | A restore into a fresh directory reproduces reviews, analyses, references, and notes, and all hashes match. |

Order: M8 (to keep the code maintainable), then M10, M9, M11, M16 (the most useful for practice), then M12–M13, M14, M15, and M17.

## 5. More ideas, from golf analyzers and skeet coaching

These are not yet scheduled.

- **Station templates.** Skeet varies by station and pair. Choose the reference group automatically from the station and pair, and show the expected turn direction.
- **"P-positions" strip.** A filmstrip of your frames at Ready, Mount, Shot 1, Shot 2, and Finish beside Elliott's, as golf apps do for P1–P10.
- **Auto phase detection from pose:**
  - Ready: the last still moment before the mount.
  - Finish: when the turn stops after Shot 2.
  - Mount: already detected from the head drop.
- **Hold-point and pick-up review.** Mark where the muzzle starts and where the target is first seen in the frame (manual points), and compare across takes.
- **Tempo ratio,** as in golf: ready-to-mount time against mount-to-shot time.
- **Fatigue view.** Measure drift across a round, for example whether head stillness gets worse on later stations. It links to Readiness.
- **Recording guide.** Overlay framing marks for a repeatable camera spot behind and to the side, so measures compare across days.
- **Drill tracker.** Each focus area links to a drill, and the Log records how often you did it. The next clip's score shows whether it moved.

## 6. Risks and limits

- Single-view 3D depth is an estimate. All angles are labeled as estimates until M13. Tolerances come from M16.
- The current composites average only two takes and are provisional. A full composite needs three or more takes in each group.
- At 30 fps a frame is 33 ms, so mount and split times are good to about ±0.03 s. Record at 60 fps or more.
- Recoil and motion blur distort the pose around the shot. Those frames are dropped, and key positions use the nearest good frame.
