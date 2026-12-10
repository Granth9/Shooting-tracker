# Skeet Tracker Video Review

Grant wants to upload one clip and see how a shooter's movement changes over the whole recording. The golf examples show the interaction he had in mind. The video, moving landmarks, 3D figure, and measurements stay on the same moment as he plays or scrubs. A saved reference gives each new review a consistent point of comparison. He can change the viewing angle to match how the phone was positioned.

The request began with Christian Elliott as the reference athlete and an avatar that could be played and viewed from any angle. Skeet Tracker uses Elliott's original recordings for synchronized video review. The animated 3D reference, projected overlay, and automated movement measurements apply to **armed** footage: every clip, Grant's and the references', shows a shooter holding a shotgun. The existing generic mannequin is a manual viewing aid.

**The gun is part of the subject, not an exception.** It covers the shoulders, arms, and sometimes the face at mount, and it moves with the body through the shot. The design never assumes an unobstructed torso. Visibility is tracked per landmark and per segment, and every readout states which landmarks it depends on.

## 1. One upload and a usable first screen

1. Open **Video Review** from a plan day or the library and upload an MP4, MOV, or WebM. Link the review to that session when opened from a plan day.
2. Open the full clip at the beginning. Keep the original timeline visible. Prepare the frame index and any compatible playback copy in the background.
3. Put the video first. Keep play, speed, playhead, frame stepping, and **Add note** together. Show the name of the current clip and the chosen reference above the viewer. Put loop boundaries, camera adjustments, and export or download actions under secondary controls.
4. With a saved baseline, offer **Compare with Day 3**. Also offer **Compare with last review** and **Choose a reference**. A baseline is selected explicitly and stays selected until Grant changes it.
5. Load saved alignment, window, notes, and view when reopening. If processing fails, keep ordinary playback available and show a retry action. If analysis needs input, ask for the smallest correction, such as identifying the shooter when two people are visible.

Use Grant's uploaded armed range clip, `IMG_8985.mov`, as the first playback, manual comparison, and pose-extraction test. It is already in the local library. Day 3 becomes the personal baseline only after Grant selects **Set as baseline**. Future reviews can compare with either that baseline or the immediately previous review. The same review should open after a refresh, a server restart, or a move to another plan-day slot.

## 2. Original video and the Elliott reference library

Keep the full, original motion available in the player. The user can watch what happens before, during, and after a selected review window, slow it down, step frame by frame, or loop the window. Notes sit on the original media timeline and jump back to the marked moment. Preserve the original download even if the browser uses a converted playback copy.

**Compare clips** displays two original recordings with a shared transport. Select a matching moment in each clip to align them. Preserve each clip's own timing and show when the comparison time lies beyond the other clip. Let the user change the alignment, play at reduced speed, and save it for later.

Provide two ways to compare recordings with different timing. **Play together** uses one pair of user-selected timestamps and preserves elapsed time from that pair. **Jump to pair** lets the user save several pairs of bookmarks and pause both players on the selected pair, even if the elapsed time between bookmarks differs. Label the pairs with names that the user enters (for example "Mount", "Trigger", "Recoil"). Changing or jumping to a pair keeps the original timestamps visible.

The reference library starts with the 2026 Nationals and Rome bookmarks. Keep each entry's source, time range, camera view where known, and a short description of what the view includes. Store broadcast bookmarks as source links and timestamps. Grant can add further authorized local reference footage. Clips with different views remain independently selectable.

| Source | Bookmarks |
|---|---|
| 2026 Nationals | Closer view at 1:26:10, wide view at 1:30:40, front-oblique view at 1:54:10 |
| Rome, station 3 | 23:00–23:41 and 39:57–40:24 |
| Rome, station 4 | 28:18–28:43 and 44:00–44:27 |
| Rome, station 5 | 34:15–34:45 and 48:01–48:23 |

Elliott's broadcast bookmarks are used for synchronized **video review only**. The app does not download or analyze broadcast video. Only local, authorized footage feeds the composite reference.

Group uploads and additional bookmarks by event. Prefer a view where the moment Grant wants to watch is plainly visible. For example, an oblique broadcast view can be helpful for watching upper-body motion while a crop may exclude the feet. Show that in the bookmark description so he can choose the view before opening it.

## 3. What the 3D rendering should look like

The dynamic view animates a blank, full-body human figure from armed recordings. It should read as a person at phone size, with a continuous torso and distinguishable head, shoulders, pelvis, knees, ankles, and feet. Start with a clean matte surface, a floor plane to make the view legible, and joint guides the user can switch on. The figure holds a plain gun prop (a simple stock, barrel, and rib silhouette). The prop's pose is derived from the hand and shoulder landmarks and is always labeled **illustrative**, because the gun's true orientation is not measured.

| Control | Expected behavior |
|---|---|
| Play or scrub | The figure moves through the whole recorded motion. Pausing freezes the pose at the displayed time. |
| Orbit | Rotate around the figure and change elevation while paused or playing. Changing the view preserves the pose and keeps the current playhead. |
| Presets | Front, side, rear, and oblique views make it easy to reset the camera and compare consistently. |
| Match view | Suggest a camera view for the clip when supported. Show the overlay immediately when the alignment is usable. |
| Adjust and lock | Refine rotation, elevation, scale, and placement, then lock and save that camera for the review. |
| Display | Choose video only, video and avatar, tracked landmarks, or an overlay of two traces. Adjust opacity when the traces overlap and label both traces. |
| Gun prop | Show or hide the illustrative gun. Hidden by default when both hands are not tracked. |

### The Elliott composite reference

The main reference is one **composite motion** built from all of the Elliott clips in the library, not any single clip. Grant's clips are compared against this motion.

- **Source clips:** only clips that exist as local, authorized files can feed it. Broadcast bookmarks stay source links for synchronized video review and are not analyzed (see section 2).
- **Phases, not clock time:** each source take is split into labeled phases (stance, mount, shot, recovery) by the user marking the boundaries. Takes are time-warped to those phases before they are combined, so different pacing does not blur the result.
- **Combining:** per joint, take the median across takes at each normalized phase time. Keep the spread (for example the interquartile range) so the composite shows how consistent Elliott is at each joint. Landmarks that are hidden in a take are left out of that take's vote.
- **Grouping:** take a separate composite for each group that moves differently (station, and single versus doubles). Grant declares which stations share a movement. Takes are never averaged across groups. Two takes make a provisional composite, and three or more make a full one. The take count is always shown.
- **Groups (declared by Grant, 2026-12-09):** stations 5 and 6 are low pairs, and stations 3 and 4 are high pairs. Each pair type is its own group, because the turn direction differs.

  | Clip | Station | Pair | Group |
  |---|---|---|---|
  | `IMG_1325` | 5 | low | Low pair, stations 5–6 |
  | `IMG_1340` | 6 | low | Low pair, stations 5–6 |
  | `IMG_6383` | 5 | low | Left out: no shot is fired in the clip |
  | `IMG_1392` | 3 | high | High pair, stations 3–4 |
  | `IMG_7480` | 4 | high | High pair, stations 3–4 (noisiest take) |

- **Handedness:** record each take's shooting side and mirror left-handed takes into the same frame before combining. Elliott and Grant are both right-handed, so none of the current takes need mirroring.
- **Body size:** Elliott is 6'0" (183 cm) and Grant is 5'9" (175 cm). Reference motion is stored in body-relative units (fractions of standing height), and the avatar is scaled to the athlete being shown. When Grant's clip is compared with the reference, both are normalized by height, so a taller athlete does not read as a bigger movement. Angles are unaffected by height. Report distances in height-relative units, and in centimeters only when scale is calibrated.
- **Views:** takes from different camera angles are combined in a shared body-relative frame from the pose model's world landmarks. The result is **illustrative** 3D, not measured. Takes from one view remain available as 2D traces.
- **Provenance:** the saved composite lists its source clips, takes, group, and model version. Adding or removing a take creates a new composite version. Reviews stay linked to the version they used.
- **Use:** the composite drives the animated avatar and the reference trace in the overlay. Grant's clips are time-warped to the same phases so the two can be compared at the same phase. The playhead keeps the clip's own time.
- **Not a score:** the composite is a point of comparison, not a claim that it is a perfect or correct form.

Store animation and view settings independently. A single saved reference should produce the same motion, timings, and landmark positions each time it loads. A new camera angle should reveal the same saved motion from that view. To improve the reference later, save a new version with its source clips and keep existing reviews linked to the version they used.

Support one upload as the normal workflow. Multiple views can improve the reference when they show the same movement and can be aligned in time. Preserve independently recorded takes separately. Different performances and edited angles do not establish the hidden geometry of any one take. If a reference only supports a 2D trace, offer that trace or an illustrative view with the supported information identified.

### What a clip can support

| Result to show | Evidence needed | Fallback |
|---|---|---|
| Tracked 2D guides | The shooter and the joints required for a particular segment are visible at the current timestamp. | Hide the affected segment and label the specific obstruction (gun, crop, another person) when known. |
| Camera-matched overlay | The clip and reference share enough visible framing and body landmarks for a stable match. Check that the overlay lands consistently across more than one frame. | Offer an editable alignment or synchronized side-by-side views. A good framing match alone does not establish depth. |
| Rotatable 3D motion | Depth evidence supports the pose, preferably from synchronized views of the same take with known camera geometry. Check the reconstruction against any independent view before calling it measured 3D. | Show verified 2D information or label an inferred 3D view as illustrative. Hide depth-dependent measurements when unsupported. |

A single phone view gives **illustrative** 3D only: the pose model estimates depth from one image. Measured 3D requires a synchronized second view of the same take.

A camera cut starts a new view. An obscured joint only affects the segments and measurements that depend on it. A clip can support torso tracking while foot spacing or the gun-side arm remains unavailable.

### Occlusion by the gun

| Region | Typical state on armed footage | Behavior |
|---|---|---|
| Hips, knees, ankles, feet | Usually visible in a full-body frame | Primary basis for first readouts. |
| Shoulders, torso | Partly covered at mount by the stock and arm | Track while confidence holds. Suppress dependent readouts when either shoulder drops below the visibility threshold. |
| Gun-side elbow, wrist, hand | Often hidden behind or merged with the gun | Hide the arm segments and the gun prop's orientation when unreliable. |
| Head and eyes | May be hidden by the stock at mount | Hide head tracking. Do not infer cheek or eye position. |

## 4. Overlay and camera matching for armed clips

The screenshots of the current overlay show guides floating in the sky and below the shoes. Those lines belong to a static template. The dynamic view should anchor each line to a visible landmark in the video. Use separate colors and line styles for the observed landmarks and the projected reference. Place the legend on the viewer and let the user show either trace by itself.

- Match the camera view as far as the clip supports it. Start from an approximate view and fit the framing. Place guides inside the displayed image area, including on portrait footage that has side bars.
- Distinguish observed points from projected reference points. If two joints are hidden, suppress their connected segment and the related readout. Mark uncertain alignment so a mismatch in framing is visible before someone interprets it as a movement difference.
- Use side-by-side playback when the views do not support a useful overlay. Keep manual controls available for small framing corrections. Save the alignment per clip.
- Show a measurement only when the necessary landmarks and view are available. Label an angle measured in the image plane as such. Reserve a 3D rotation readout for a capture with sufficient depth evidence.
- Use actual video timestamps for the overlay and curves. A variable-frame-rate video can have uneven time gaps between adjacent frames. A seek should update the video, overlay, avatar, and measurement cards to the same displayed moment.
- Pause at an interesting moment, select a measurement, and see the corresponding landmarks light up. The user can follow that measurement along the timeline and save a timestamped note. Keep the original continuous movement available even when bookmarks or peaks are selected.
- Smooth landmarks over time without bridging gaps. A gap caused by occlusion or a camera cut stays a gap in the overlay and in the curves.

A useful first implementation has one timeline and one obvious answer to the question **what am I looking at right now?** Camera sliders, previews, and rendering options support that workflow.

### Pose extraction

- Pose is extracted **in the browser** with MediaPipe Pose Landmarker, using the most accurate (heavy) model. The model and WASM files are vendored under `static/` so the feature works offline.
- Extraction samples the clip at the frame-index timestamps, not at a fixed rate, so variable-frame-rate video stays accurate.
- The browser uploads the results once. The server stores them with the model name and version. Playback and scrubbing read stored landmarks and never re-run the model. Re-extraction creates a new analysis version and leaves earlier ones in place.
- Store, per frame: timestamp, 2D landmarks, model world landmarks, and per-landmark visibility. Store user corrections separately so they survive re-extraction.
- When two people are visible, ask the user to click the shooter once, then keep tracking that person.

## 5. What the movement review should show

These readouts apply to armed clips. Compare movement with a saved personal or reference clip and make the relevant lines visible in the same frame. Each measurement should show its label, units, and which landmarks support it. If a difference looks meaningful but the views are mismatched, show the quality limitation.

| Readout | What the user should see |
|---|---|
| Torso lean | Use the line from the midpoint of the hips to the midpoint of the shoulders. Report its angle from the defined vertical, with the view and angle sign labeled. Mark the result unavailable if the vertical or either midpoint is unreliable, including when the gun hides a shoulder. |
| Shoulder and pelvis rotation | Use each segment's left-to-right landmark line and measure its orientation about vertical in a supported 3D coordinate system. Report change from the selected reference frame. A 2D shoulder or hip-line tilt gets its own label. Shoulder readouts are often unavailable at mount. |
| Dips and rises | Track the vertical change of the hip midpoint from a selected starting frame. Display normalized image displacement on fixed-camera footage. Report physical distance only when scale and perspective are calibrated. |
| Lateral shifts and lunges | Show sideways hip displacement relative to the starting frame. Show the foot trace beside it so the viewer can see whether there is also a step. Flag camera translation or zoom if it could account for the apparent shift. |
| Feet and base | Highlight visible heels and toes. Use heel-to-heel distance for spacing and heel-to-toe direction for each foot, with the view and units labeled. Use floor-plane measurements only when the floor is calibrated. Hide a reading when the necessary feet are obscured. |
| Timing | Plot each supported quantity over the original clip time. Indicate gaps for unavailable samples. Let the user jump between labeled bookmark pairs without altering the clip's playback speed. |

The first readouts to build are the ones that do not depend on the gun-side arm: torso lean, hip dips and rises, lateral shift, and feet and base. Shoulder rotation follows once the extraction results show how often the shoulders stay visible.

The golf references establish three interaction requirements. The skeleton overlay follows the joints on screen. The 3D view offers an alternate angle on the same moment. The readout cards change through playback and let the user inspect what moved. Use Skeet Tracker's own visual design. A clear change with supporting landmarks is more useful here than a single form score.

## 6. Storage and implementation milestones

Keep original files and any playback copies on disk. In SQLite, retain clip metadata, review status, session attachment, reference selection, timing anchors, named bookmark pairs, notes, and camera settings. For analysis, also retain the reference version, the analysis version and model name, timestamped landmarks with visibility, and any user corrections. Keep the original playable while indexing or rendering, and preserve edits if processing is retried.

| Milestone | Evidence it works |
|---|---|
| M1. Video review and library | From Day 3, upload a phone clip, watch its full timeline, save a note, and reopen it. The Nationals and Rome bookmarks land at their displayed source times and show their view and description. |
| M2. Synchronized comparison | Select two local clips, align a chosen moment in both, and verify that playback, seeking, slow motion, frame steps, and loops preserve the offset. Named pairs are saved and **Jump to pair** pauses both clips on it. Reload and verify the same alignment. |
| Spike. Pose on armed footage | Run extraction on `IMG_8985.mov`. Report, per joint, the fraction of frames visible through stance, mount, and shot, and the observed landmark error on hand-labeled frames. Decide whether the model is usable before building M3–M5 on it. |
| M3. Pose extraction | Extraction runs in the browser, uploads once, and reopens from storage after a server restart. Retry preserves user corrections. Gaps stay gaps. |
| M4. Overlay and readouts | Open an armed clip and see guides follow visible joints. Toggle the reference trace, adjust and lock the camera, and verify that a hidden shoulder or cropped foot suppresses its readout. |
| M5. Animated reference avatar | Play one saved reference from side and oblique views at the same timestamp. The figure animates through the full take. Rotating the camera preserves that motion and timing. The gun prop is labeled illustrative. |
| M6. Repeatable review | Compare a second capture from a different angle against the same saved reference. The app either aligns the supported view or makes the fallback clear. Optional multi-view triangulation for measured 3D. |
| Everyday use | The old clip can be reviewed without becoming the baseline. A later clip can open against Day 3. Saved reviews follow their plan session after a move. Playback and notes remain usable on a narrow screen and when processing fails. |

## 7. Verification with actual clips

Verified in Chrome that `IMG_8985.mov` opens, scrubs, and steps forward by a frame. Its local frame index contains 765 entries. The two-clip comparison with this specific upload still needs a second recording.

| Test | What counts as a pass |
|---|---|
| Grant's `IMG_8985.mov` | Open the actual upload at the beginning and verify that the portrait video plays, scrubs, and steps through its full duration. In a saved comparison with another authorized recording, align playback at a user-selected moment and reopen the saved note and alignment. Keep the fixture as a test review until Grant explicitly selects a baseline. |
| Different clip durations and frame rates | Start the comparison from a pair of bookmarks, step to adjacent frames, and seek outside the overlap. At rest after a seek, each pane should show the available frame corresponding to its own requested time, within one frame interval on that clip. Display an out-of-range state when applicable. |
| Armed shooter, fixed camera | Use a fixed-camera, full-body clip with the shooter moving from stance through mount, shot, and recovery. Manually label visible points at the start, mount, and shot. As a first prototype target, the drawn guide should land within 5% of the visible body height at those marked frames for the points that are visible. Record the observed error, with the threshold treated as a prototype target. |
| Gun occlusion | At mount, the occluded shoulder, gun-side arm, and head segments go unavailable and their readouts are suppressed. Hips, knees, and feet stay tracked, and playback continues. |
| Second view of the same take | Use a synchronized second view of the same take. Freeze at one timestamp, orbit the avatar, then scrub forward. The model pose, projected landmarks, and displayed measurements should follow the new timestamp together. Validate the reconstruction against the second view before presenting measured 3D values. |
| Crop, obstruction, or camera cut | Test a cropped foot, a person passing in front, and a camera cut. The affected guide and metric should go unavailable. Clear regions remain usable, and playback continues. |

## 8. Screenshot references

### Grant's current Video Review

![Screenshot of IMG_8985.mov with the fixed posture guide floating above the subject and below the feet](docs/video-review-screenshots/static-overlay.png)

The overlay screenshot shows the failure the dynamic guide must address. The guide's placement does not follow the person on the video. The primary playback row also becomes hard to scan when window controls sit directly beside it.

![Screenshot of IMG_8985.mov beside the generic neutral mannequin](docs/video-review-screenshots/neutral-mannequin.png)

The side-by-side screenshot shows the clarity of a blank figure and the limit of the static prototype. The rendering has a fixed pose even though the video has a timeline. A dynamic avatar should respond to that timeline while retaining the ability to orbit.

### Golf examples from the design discussion

![Zepp example with original video, a rendered avatar, and a separate measurement screen](docs/video-review-screenshots/zepp-video-avatar-metrics.jpg)

The Zepp panels illustrate the three ways to inspect a recording. Skeet Tracker should let the user switch between the original video, rendered view, and measurements without losing the current moment. [Zepp screenshot source](https://www.golflux.com/wp-content/uploads/2023/05/Zepp-Golf-Swing-Analyzer-App.jpg)

The supplied Sportsbox example shows two avatars with live **Pelvis Turn** and **Chest Bend** cards. Use it as a reference for showing which number belongs to which clip. The portrait screenshot with yellow joint markers shows why the trace needs to be drawn on body landmarks within the video. The 18Birdies example shows how a highlighted region can make an observation legible without covering the whole body. The blank gray mannequin image informs the avatar appearance.

## Current implementation

Built and working:

- **Side by side (posture lines on both).** Compare draws the same lines on both videos: shoulder bar, hip bar, spine against a vertical with an arc, front leg, heel-to-heel bar and head bar (same colors as the 3D lines). A table under the videos gives both shooters' values at that moment with the difference in plain words ("12 cm wider", "About the same"). The comparison clip defaults to another shooter's clip at the same station and pair, lined up on Shot 1. Comparison choices are labeled by athlete, station and pair.
- **What to work on** leads each item with "Change: …", then the numbers, then "Why it matters" folded away. A derived check flags feet that move between setup and Shot 1. Shot 1 now also records stance.
- **3D comparison.** You and the reference stand **side by side** (default; they stay apart across the screen from any orbit angle) or **overlaid**. Each figure carries measurement lines: spine against a vertical with an arc, shoulder and hip lines, front-knee leg, head-height bar and a heel-to-heel line on the floor. Value tags (spine, shoulders, knee, feet in cm, head after mount) sit beside each figure; yours are green when within the measure's tolerance of the reference, orange when off. Both figures hold a gun drawn from the hands (grip at the trigger hand, barrel through the front hand). Buttons under the view: Side by side, Overlaid, Lines & angles, Gun, plus the view angles. Saved in `display.layout`, `display.lines`, `display.gun`.
- **Feet distance.** Stance (heel to heel, % of nose-to-heel height) is also shown in centimeters, using each shooter's entered height × 0.92: on the 3D figures, as a heel-to-heel line with a chip on the video, and next to the % in the scorecard.
- Local upload and playback, ffmpeg frame index with variable-frame-rate timestamps, optional playback copy, and download of the original.
- **M1.** Video-first layout with one transport row (play, frame steps, speed, **Add note**). Loop, window, sound, camera, download, and delete sit under secondary controls. The current clip and the chosen reference are named above the viewer.
- **M1.** **Compare with Day N** (baseline), **Compare with last review**, and **Choose a reference**. New reviews open on the full clip.
- **M1.** Clip details for every clip: athlete, height, shooting side, event, station, singles or doubles, high or low pair, and camera view. References are grouped by athlete and sorted by station. Multiple reference files can be uploaded at once.
- **M1.** Library bookmarks show camera view and description, are grouped by event, and can be extended with user bookmarks.
- **M2.** Play together from an explicit alignment pair (a frame in each clip). Seeks, frame steps, slow motion down to 0.1×, and loops keep the offset. Each pane snaps to its own indexed frame, and a pane that falls outside its clip says how far before or after it the moment lies.
- **M2.** Named bookmark pairs per comparison: save, rename, re-time to the current frames, delete, and **Jump to pair**, which pauses both clips on the pair and makes it the play-together alignment.
- Timestamped notes, saved settings with a revision check, personal baseline, and plan-day attachment that follows swapped sessions.
- **Spike.** MediaPipe Pose Landmarker (heavy, tasks-vision 1.3.0) runs on all six armed clips. Visibility is counted where a landmark's visibility is at least 0.5:
  - Shoulders and hips are visible in 100% of frames on every clip.
  - Near-side knees, ankles, and heels are usually visible. On `IMG_8985.mov`, heels are visible in 91–100% of frames.
  - Elbows and wrists are rarely visible, because the gun and the far side of the body hide them.
  
  The model is usable for the four readouts that avoid the gun-side arm. Arm readouts stay off. Hand-labeled landmark error has not been measured, because no frames have been labeled yet. The **Check and correct landmarks** panel records labels for that measurement.
- **M3.** Pose extraction runs in the browser. The model and three.js are vendored under `static/vendor`, and nothing is loaded from the internet.
  - Choose **Analyze** to run extraction. **Pick the shooter** follows the person you click, which matters when bystanders are in the frame.
  - Each run is saved as a new analysis version, and it reopens from storage after a restart.
  - Corrections (shooter, moved joint, hidden joint) are stored separately, so they survive re-analysis.
  - Smoothing never bridges a gap. A camera cut splits the track into segments.
- **M4.** The **Landmarks** view draws the tracked skeleton. When the reference trace is on, the reference skeleton is drawn dashed on top, placed at the hips and scaled to body height. It is time-aligned by phase marks (Ready, Mount, Shot 1, Shot 2, Finish).
  - Shot 1 and Shot 2 are suggested from gunshots in the audio. A suggested mark stays italic until you confirm it.
  - The readout cards are torso lean, dip, lateral shift, foot trace, heel spacing, shoulder line tilt, and hip line tilt. Each card shows a sparkline, the reference value, and the difference. When a joint is hidden, the clip is cropped, the camera moves, or the camera cuts, the card says so instead of showing a number.
  - **Camera matching** finds the view angle at which the clip's own 3D pose best fits its 2D landmarks. Fit error under 4% of height counts as matched, and under 8% as approximate. **Use matched view** applies that view.
  - Readouts warn when the reference was seen from a view more than 30° away.
- **M5.** The **3D figure** view animates your motion and the reference (orange ghost) in a height-normalized body frame, with the floor and orbit controls. Presets are 0°, 45°, 90°, 135°, and 180°, and you can lock the camera. The gun prop is off by default and labeled illustrative.
- **Composite reference.** **Build a reference motion** saves a named, numbered version. One take makes a single-take reference. Two or more make a composite; with only two, it is marked provisional.
  - Takes are aligned by Mount, Shot 1, and Shot 2.
  - Each joint is the median over the takes that see it, and spread is the interquartile range.
  - Each version stores every take's key-position values, which give the "range of takes" on the scorecard.
- **Grouping rule (from Grant).** Stations 5 and 6 are low pairs. Stations 3 and 4 are high pairs. The turn direction differs between the groups, so they are never averaged together.
- **Key positions scorecard (golf-analyzer style).** Measures are 3D angles from the body-frame pose, so they compare across camera angles. They are listed below.

  | Measure | Definition |
  |---|---|
  | Spine bend | Forward bend from vertical |
  | Side bend | + toward the front foot |
  | Hip turn | Hip-line rotation since setup |
  | Shoulder turn | Shoulder-line rotation since setup |
  | Shoulder–hip separation | Change since setup |
  | Front knee flex, back knee flex | 180° minus the hip–knee–ankle angle |
  | Head lift | Nose above the hips, against Mount |
  | Head still at the shot | Nose against the shoulders over the 0.15 s before the shot |
  | Stance width | Heel to heel |
  | Hips over front foot | Hip center along the ankle line, −50 to +50 |
  | Mount to Shot 1 | Seconds |
  | Time between shots | Seconds |

  - The tabs are Setup, Shot 1, Shot 2, and Between shots.
  - Each row shows your value, the reference value, the range across the reference's takes, your earlier clips (grey dots), and a 0–100 score. A value inside the reference's own range scores 100, and one tolerance away scores 75.
  - The match score is the mean of the row scores.
  - A warning appears when you turn the opposite way from the reference, because that means a different station or pair.
  - **Closest references** scores the clip against every saved version. If nothing is chosen, the best one is picked automatically.
- **Angle labels on the video.** The labels show spine bend (with a vertical guide and an arc), shoulder turn, front knee, and head lift after Mount, each with the reference's value at the same phase-aligned moment. Green means within tolerance and orange means outside it. **Angle labels** turns them off.
- **Reliability.**
  - 3D frames whose torso or hip length jumps by more than 20–35% are dropped as distorted, from recoil or blur. Key positions use the nearest good frame within 0.1 s.
  - Physically implausible values are discarded, not scored.
- **Automatic phase suggestions.**
  - Shot 1 and Shot 2 come from the audio. Echoes are rejected when they arrive within 0.6 s and are weaker than 60% of the shot.
  - Mount comes from the head dropping onto the stock: the last moment the nose-over-shoulders height was near its pre-mount level.
  - All suggestions are italic until confirmed.
- **Ideas taken from the ChatGPT plan.**
  - Keyboard shortcuts: Space plays, ←/→ step a frame, Shift+←/→ move 1 s, N writes a note, L draws a line, A measures an angle, S saves a still.
  - Golf-style **Line** and **Angle** drawing tools. Lines report degrees from vertical. Drawings stay fixed while the clip plays.
  - **Save still** writes a PNG at the video's resolution, with the overlays that are showing.
  - SHA-256 duplicate-upload refusal. Older uploads are hashed on the first check.
  - Recording quality line: resolution, fps, codec, and warnings for dark, washed-out, blurred, low-resolution, or low-frame-rate footage, plus a 60 fps tip.
- **What to work on (M7).** A ranked list of the largest gaps against the reference's own range of takes. An item is raised when you are more than one tolerance outside that range. Each item shows:
  - the evidence (you, the reference, and his range);
  - why it matters;
  - a drill;
  - **Jump to the moment**;
  - **Show me next to Elliott**, which opens Compare clips with your clip and the matching Elliott take paused at the same phase.

  The checks are head settling before each shot, head lift between shots, mount timing, time between shots, rocking back or folding forward, hip and shoulder turn between shots, sway, side bend, spine bend, and stance. The checks come from ISSF and NSSA fundamentals (rotation from the hips and torso, the stock meeting the cheek before the shot, "wood to wood", the seesaw mount). Items that match the reference are listed as strengths. The plan is in `docs/SKEETAI_PLAN.md`.
- **3D view angles.** Buttons on the 3D stage: Front, Front-hand side, Back, Gun side, Behind and above, Top, and Camera view. A legend reads "Grey: you, Orange: reference". The allowed tilt is raised to 85°.
- **Real data (2026-12-09).**
  - Pair types are tagged.
  - `IMG_1392` Shot 1 was corrected to 3.16 s. 3.50 s was an echo; the break is visible in the frames.
  - `IMG_6383` fires no shot in the clip. The loud sounds are other shooters, so it is left out of the shot-aligned composites.
  - Saved references:
    - Elliott · Low pair (Stations 5–6), a 2-take composite
    - Elliott · High pair (Stations 3–4), a 2-take composite
    - Station 3, 4, 5, and 6 single takes
  - `IMG_8985` scores closest to the high-pair composite (84). It turns the opposite way from the low pair.

Open items:

- **Station and pair for `IMG_8985`.** They are not tagged yet. The turn direction suggests a high pair.
- **Low-pair composite.** It is provisional until a third low-pair take is added. `IMG_6383` could be used with a manual Mount mark only.
- **Hand-labeled landmark error.** Label a set of frames in the **Check and correct landmarks** panel to measure it.
- **M6 measured 3D.** Triangulation needs synchronized footage from at least two cameras, so it is not built. The 3D figure and angles are single-view estimates.
- **Not taken from the ChatGPT plan.** The plan limits pose to unarmed footage and avoids technique comparison, which conflicts with this spec's armed-footage design. React and Alembic would replace the existing stack. Journal, scores, and dashboard already exist elsewhere in Skeet Tracker.
