# WO GALI — V6.3 FINAL LOCK

Ghost design · reveal timing · camera · movement · transitions · sound · EP-36 to EP-39

| | |
|---|---|
| Status | LOCKED. EP-36, EP-37 and EP-38 are bound to the files on `main` at `ce64980`. EP-39 is bound to `STORY_39_Islamabad_Airport_ka_Bhootiya_Runway.md` in open PR #42 (head `41f18df`), which is still waiting for your audits |
| Replaces | Gemini Agent V6.2 guide wherever the two disagree |
| Does not change | Any Hindi VO text. Every change is a picture, edit or mix change, listed as a patch per episode in §5. No story file has been edited yet |
| Frame basis | 24 fps everywhere, because Google Vids generates 24 fps. 1 frame (f) = 41.7 ms |
| Auditor | Kiro, working independently of Gemini V6.2 |

---

## 0. Read this first

### 0.1 What was audited

| Input | Status | What I did |
|---|---|---|
| Gemini V6.2 HTML guide | Not received. Only your one-paragraph summary reached me | Audited every claim in the summary and the two mismatches you named. The rest of the guide is unaudited |
| 7 reference images | Received | Ranked all 7 (§2.1). Images 3 and 6 are the same poster. Image 7 (*The Scarecrow's Watch*) is not from The Nun/Conjuring set |
| 3 trailers | Not attached | YouTube blocks this sandbox, so I measured web copies whose runtimes match the Warner Bros. uploads: *The Nun* teaser (93 s), *The Nun II* trailer (132 s), *The Conjuring: Last Rites* trailer (146 s). I measured frame by frame (luma, shadow coverage, cuts, flashes, fades), audio in 10 ms steps, and EBU R128 loudness. Method in Appendix A |
| Locked scripts | `productions/STORY_36/37/38_*.md` on `main`, `STORY_39_*.md` in PR #42 | Checked every ghost description, beat time, audio line and transition against your four briefs |

### 0.2 The main finding: your four briefs do not match the scripts

Agent 2 and the Vids prompts generate from the repo files. None of the four episode briefs in your message matches them.

| EP | Your brief | What the script actually says | Lock |
|---|---|---|---|
| 36 | Car backseat. Bloody hand on the steering wheel. Red bangle climax | She never enters the car. The mirror shows her outside: पहले खंभे पर, फिर पास के बस स्टॉप पर, फिर ठीक बंपर पर. Every image prompt says the reds appear "never as blood". The red bangles belong to Sana and clink at 46.78 s. The payoff is Sana's crawling mole | Backseat ✗. Bloody hand ✗. Bangles stay as the 46.78 s setup beat. Climax = mole + eye-lock |
| 37 | WHITE SARI (fixing Gemini's ochre shawl). Hair hiding two hollow eye pits | "wet faded maroon cotton sari" (the word maroon appears 34 times). The face never appears. The only shawl is the tea seller's brown wool one, which is probably where "ochre shawl" came from | WHITE, per your instruction; the VO names no colour. The face is shown once, at the final sting, behind the hair. Both need the §5.2 patch before Agent 2 runs |
| 38 | 1995 winter night. Floating, legless passengers. Lake bus with blood in the fuel tank | Present-day bus, red maple leaves, a sudden supernatural cold. One standing old man (वो बैठा तक नहीं, तनकर उतर गया). No lake, no fuel tank, no blood | All ✗. Those details come from the original 1995 legend. Using them needs a new VO |
| 39 | Burned ghost plane landing in fog. Hanging burned skeletons staring at a night guard. Ground-crew vest is a mismatch | A real, plain white airliner holds short of the runway. The humans are Captain Faraz and First Officer Sana. The ghost is one dead ground worker in a red muffler and a yellow reflective vest, and the VO depends on that: फराज कभी खुद रातों को सामान लादता था | Burned plane ✗. Skeletons ✗. Night guard ✗. The vest stays because it is the script's ghost. I only dull it and change his eye colour (§5.4) |

If you have different locked scripts somewhere else (for example inside Gemini's guide), send them and I will re-bind §5. Until then, §5 follows the repo.

### 0.3 Other blockers

| # | Issue | Evidence | Lock |
|---|---|---|---|
| B1 | VO length | Your spec says 580–590 characters. The file headers say 590–595. Actual counts: EP-36 592, EP-37 591, EP-38 594, EP-39 594 | Choose one. If 580–590 stands, trim 2 / 1 / 4 / 4 characters. B2 applies either way |
| B2 | Runtime | The files allow "Hard Maximum Voice Duration 53.0s". This lock adds a 1.20 s hold and the 0.625 s F-FINAL tail after the VO, inside a 52.00 s cap | VO end T ≤ 50.17 s. If ElevenLabs runs long, raise the speed or tighten pauses. Never cut words. Never shorten the hold below 1.00 s |
| B3 | Safe zone | Every prompt says "central 80%, bottom 12% free". Shorts and Reels overlays cover about the bottom 35% and a right-hand button rail | Replace with the §3.2 zone map. The prompts that currently put key detail under the UI are listed per episode in §5 |
| B4 | Ghost blinks | Every VID style line asks for "natural eye blinking ... throughout the complete clip from opening frame to closing frame" for all characters, while the ghost beats say "never blinks" | Append the Ghost Exception (§3.4) to every VID prompt that shows a ghost or a possessed human |
| B5 | "Nuqta-free" | 2–6 nuqta signs per script, all in ड़/ढ़ (सड़े, उखड़, बूढ़े, खिड़की ...). Zero Urdu-loan nuqtas (क़ ख़ ग़ ज़ फ़) | Locked as allowed; earlier titles already use पड़ोसी and बूढ़ी. Tell me if you meant zero U+093C |
| B6 | Eye colour drift | EP-36 uses white pinpoints, EP-38 pale grey irises, EP-39 pale yellow pinpoints | DNA = white pinpoints (§2.3). EP-38's grey irises stay because that ghost must pass as alive (state S2). EP-39 changes to white, because yellow pinpoints read as glints of the amber runway lights around him |

### 0.4 Law card (permanent, applies to every episode)

1. 24 fps timeline, 1080×1920. END ≤ 52.00 s. VO end T ≤ 50.17 s.
2. Frame 0 already shows the ghost or its clue. Hard cut at exactly 6.00 s.
3. Ghost DNA is fixed (§2.3): white pinpoints in black sockets, closed mouth, ash skin, stillness. The outfit changes per story. States S1–S4 control how much DNA a scene shows.
4. The ghost never blinks, breathes or sways. It is never seen walking. It moves only on scripted beats.
5. Every reveal happens inside a vertical frame native to the location. Each proximity ladder repeats one identical framing.
6. Ghost eyes sit in the Eye-Lock Zone (x 140–820, y 480–1100). Story clues sit in x 65–888, y 290–1248.
7. Every episode ends on an EYE-LOCK STING at T + 1.20 s, then the 15-frame F-FINAL tail (3 f lock, 2 f black, 7 f lock, 3 f black), then the loop.
8. Before the final sting, the beds drain for 2.0–2.5 s under the last line, then a 1.20 s VO-free hold sits on room tone at −52 to −58 dBFS.
9. Flicker uses only F-REVEAL, F-STROBE and F-FINAL. Maximum 4 events per Short. Never more than 3 flashes in any one second.
10. Dark Fade is 14 f, only at a change of location or time, at most 2 per Short.
11. Raw AI clip audio is muted. All sound comes from the manual pack (Pixabay, Freesound CC0, Sonniss GDC; never the BBC archive).
12. Master at −14.0 LUFS ±0.5, true peak ≤ −1.0 dBTP, LRA 7–11 LU. Every sting carries a 120–250 Hz body and a 2–5 kHz crack so it survives phone speakers.

---

## 1. Audit of Gemini V6.2

### 1.1 What the trailers actually do (measured)

| Metric | *The Nun* teaser (2018) | *The Nun II* trailer (2023) | *Last Rites* trailer (2025) |
|---|---|---|---|
| Runtime, frame rate | 92.9 s, 23.976 | 132.0 s, 23.976 | 145.6 s, 23.976 |
| Shots, median shot | 18, 3.3 s. Long takes, including an 11.9 s ghost stare and a 23.7 s corridor sequence with no visible cut | 129, 0.54 s | 137, 0.63 s |
| Shots of 1–4 frames | 0 | 45 | 40 |
| Deep shadow, median picture frame (black and title frames excluded) | 94% | 86% | 73% |
| Deep shadow on ghost-reveal frames | 95–97% | 72–93% | 51% (lit mirror room) to 99.6% |
| Integrated loudness, LRA, sample peak | −13.0 LUFS, 11.9 LU, +0.2 dBFS | −14.1 LUFS, 19.4 LU, −0.4 dBFS | −14.2 LUFS, 10.8 LU, −0.2 dBFS |
| Sound before the big hits | 63.4 s hit: about 11 s under −30 dBFS first. Final lunge at 79.75 s: a 2.6 s riser, no silence | Final scare at 122.6 s: drain 120.0→121.4 s, near-silence 121.4–122.2 s, a 0.4 s rising lead-in, then the hit | 22.8 s: drain 20.0→22.6 s (−17 → −57 dBFS), then the hit. 90.1 s: drain 87.0→89.8 s (−22 → −61 dBFS), then the hit |
| Hit level (30 ms RMS) | −4.9 dBFS | −4.5 dBFS | −4.8 and −5.3 dBFS |
| Hit to cut-to-black | 0.65 s | 0.29 s | 0.74 s and 1.48 s |
| Flash and flicker | None | Bursts built from 1–4 f pieces. 56.3 s: 6 f with two bright flashes. Final burst 122.27–122.89 s: 2 f black, 3 f ghost in darkness, 2 f lit ghost, 8 f lunge, then black | Opens with press-camera flashes of 2–3 f at 1.46, 2.54, 2.71 and 2.96 s. More 1–3 f flashes at 60.4 s and between 101 and 118 s |
| Fades | Fade-ins 0.46–0.96 s. Black holds 0.25–2.75 s | Fade-ins 0.21–1.38 s | Fade-ins 0.21–1.17 s. Black holds up to 3.17 s |

"Deep shadow" means luma within about 11% of black.

Reveal staging seen in the trailers:

- **Look away, look back.** *The Nun* teaser, 60.0–63.5 s: the camera whips off Irene to an empty corridor and back, and a dark nun is now standing behind her; the hit lands at 63.4 s. The ghost is never seen moving.
- **Hidden in plain sight.** The same nun then stands motionless behind Irene's shoulder for about 16 s. Irene turns to face it, it lunges at 79.75 s, and the film cuts to black 0.65 s later.
- **Far, gone, near.** *Last Rites*, 21.3–22.9 s: a red-lit figure is glimpsed in a far doorway, disappears for about 0.7 s of near-silence, then appears beside the woman's head on the hit.
- **Pure burst.** *The Nun II*, 122.27 s: nothing, then a 15-frame burst, then black.
- **Stillness as the image.** After a 3.5 s text card, *The Nun* teaser holds a frontal stare of the ghost face for 11.9 s (3.50–15.43 s) in one shot, lips parted, no roar.

### 1.2 Verdicts

| V6.2 rule (from your summary) | Verdict | Evidence | Locked version |
|---|---|---|---|
| Lock every Short into tall 9:16 doorway, mirror and ceiling-edge frames | KEEP for reveal shots. REJECT for every shot | All three trailers stage reveals inside a vertical frame-within-frame: the stone corridor (*Nun* teaser 54–80 s), the end of the magazine-rack corridor (*Nun II* 88.5–90.4 s), doorways (*Last Rites* 52.5 s and 126 s), the mirror room (*Last Rites* 75–91 s). Image 2 does the same with an arch. Context shots are not framed that way, and forcing it would break the locked footpath (EP-37), bus (EP-38) and cockpit (EP-39) layouts | Every reveal uses a vertical frame native to the location (§3.3). A ceiling-edge face stays below y 290 px, under the top UI |
| Rapid 2–4 frame flicker strictly for appearances and climax shocks | KEEP, with 3 fixes | Measured pieces are 1–4 f, mostly 1–3 f, grouped into 5–15 f bursts. *Last Rites* also uses a flash burst as its opening hook | (1) A hook flicker is allowed when it reveals the ghost. (2) Each pattern gets an exact frame map (§3.5). (3) Photosensitivity cap: at most 3 flashes in any second, no full-screen saturated-red flashing. The summary has no cap |
| Full 1.5–2.5 s dead silence right before the final sting | FIX | No measured hit followed digital silence. The sound drains over 2.4–2.8 s, falling 35–45 dB, and ends in 0.6–1.5 s of near-silence at −49 to −61 dBFS, sometimes with a 0.4 s rising lead-in. The only digital silence in the three trailers is the teaser's opening title card. *The Nun*'s final scare used a riser instead of silence | DRAIN → HOLD → HIT (§4.2): beds drain under the final line, then a 1.20 s VO-free hold on room tone, then the sting |
| Maps the setup across EP-36 to EP-39 | REJECT as delivered | Ochre shawl (it is the tea seller's), ground-crew vest (it is the script's ghost), plus the brief mismatches in §0.2 if they came from the guide | §5 |
| Copy-ready SFX pack | Not auditable | Not received | Replaced by §4.4 |
| dB mix hierarchy | Not auditable | Not received | Replaced by §4.5, anchored to the measured trailer levels |
| Master ghost image prompt | Missing | — | §2.6 |
| 60–75% black shadow (your DNA brief) | KEEP as a graded band | The trailers run darker (73–94% median deep shadow), but they are graded for dark cinemas. Phones are watched in lit rooms at low brightness, and flat cel colours band when crushed | Hook 55–65%, story 60–70%, reveal and peak 70–80%, thumbnail 48–52% |

### 1.3 Gaps the V6.2 summary does not cover (all locked below)

24 fps frame basis · pixel safe zones · the blink conflict in the VID style line · photosensitivity · phone-speaker translation of stings · SFX licences · runtime maths for the hold · raw AI audio rule · IP guardrails (no Valak look-alike).

---

## 2. Ghost design

### 2.1 The 7 references, ranked

| Rank | Image | Verdict | Reason |
|---|---|---|---|
| 1 | Image 3 = image 6 (the same poster). Fire-and-embers poster, frontal closed-mouth stare | **#1 BASE FACE** | The face is the only large pale shape, set inside a black hood mass, so it reads at feed size. Two small bright eyes in black sockets survive compression and small screens. Mouth closed, frontal, symmetrical: the eyes address whoever holds the phone. The black mass forms a tall shape that fills 9:16 |
| 2 | Image 2. Stone-arch one-sheet; the face floats in the black apex above the nun with the lantern | **STAGING MASTER**, not the face | The best reveal staging in the set: ghost above and behind the victim, inside a tall arch, roughly 80% black. The face is too small and low-contrast to design from |
| 3 | Image 4. Blue poster, red eyes | Reject the eyes | The closed mouth is right, but glowing red irises read as a cartoon demon |
| 4 | Image 1. "The Conjuring 2" poster | Reject | Open mouth with teeth. A child with pale, possessed-looking eyes is the foreground subject, which is our red line. Crucifix on the wall (our prompts ban religious symbols) |
| 5 | Image 5. Full-moon poster, screaming mouth | Reject | The roaring-jaw trope you banned, plus red eyes |
| 6 | Image 7. *The Scarecrow's Watch* | Reject | Not from the set. A burlap creature with button eyes reads as a Halloween prop, and there is no face-in-shadow to work with |

Images 1, 4 and 5 look like fan or AI composites. The official teaser itself uses the closed-mouth stare.

### 2.2 Take and drop (keeps us clear of the Warner Bros. design)

- **Take:** a pale, skull-tight face inside a black mass; two small bright eyes in black sockets; a frontal, symmetrical, closed-mouth stare; a cold key light from above and in front; the body dissolving into black.
- **Drop:** nun habit and white coif; cross and chain; Valak's dark lips and painted contour lines; fire and embers; double exposure; poster typography; red or yellow irises.
- **Never type** "Valak", "The Nun" or "Conjuring" into any prompt.

### 2.3 Tailored Suit DNA (fixed in every episode)

| Part | Lock |
|---|---|
| Skull | Narrow, skull-tight face; hard high cheekbones; deeply hollow cheeks; thin straight nose bridge; sharp jaw. The skull shows under thin skin |
| Skin | Ash-grey corpse skin with a cold green-grey undertone and faint darker grey veins at the temples and neck. No wounds by default |
| Eyes | Deep black hollow sockets with no visible lids, each holding one tiny glowing white pinpoint. Never blinks |
| Mouth | Closed: dry, cracked, colourless lips in a flat line. Never a roar. The most allowed is a one-sided pull (EP-36 canon) |
| Hands | Long thin ash-grey fingers with long cracked black nails |
| Body | Adult, tall, emaciated, limbs slightly too long. Casts no shadow wherever the script says so |
| Light | One motivated cold key from above and in front on the face and hands, a thin cold rim, everything else to black |
| Shadow | Hook 55–65% · story 60–70% · reveal and peak 70–80% · thumbnail 48–52% |
| Stillness | Zero blinks, zero breath, no idle sway. Hair, veil and cloth ignore wind |
| Palette | #050608, #0B1622, #0D1F26, #1B3A42, plus one story accent. Never pure #000000 |

### 2.4 Wardrobe swap (changes per story)

Apparent age, ethnicity and gender · outfit and its condition · hair · props · the story's anomaly (reversed feet, hovering, taut strap, folding wrist) · one accent colour · DNA state.

### 2.5 DNA states: how much of the DNA a scene shows

| State | What shows | Used in |
|---|---|---|
| S1 HIDDEN | The face is covered (veil, hair, muffler) or turned away. At most the two pinpoints show | EP-36 bride (hook, lamp post, mirrors 1–2) · EP-37 (whole story) · EP-39 (muffler, eyes only) |
| S2 PASSING | Looks alive. Pale grey unblinking irises in hollow sockets. Only "tells" give it away | EP-38 stranger · EP-38 commuter at the end |
| S3 BORROWED | Wears a loved one's face, with one leak (a socket, a crawling mole) | EP-36 bride from 18.33 s · Sana at the end |
| S4 TRUE | The full DNA face | Thumbnails and future climaxes only. EP-36 to EP-39 never show it in the story, which keeps it in reserve |

### 2.6 MASTER 2D GHOST PROMPT (copy-paste)

Fill the four bracketed slots, then paste the prompt into a fresh ChatGPT image chat. The output is the episode's **GHOST-REF**: an identity reference for Agent 2 and for Vids Ingredients, never a story frame.

```
STRICT OUTPUT RULE: Generate ONLY ONE single 9:16 vertical image (1 image total, no second variation, no split-panel or collage). WO GALI V6.3 GHOST MASTER REFERENCE, portrait 9:16 composition for 1080x1920 delivery; if the canvas is 1024x1536 or 1024x1792, still compose for 9:16. Smooth 2D webtoon horror cartoon illustration, uniform black ink outlines, flat cel-shaded colors, no 3D, no photorealism, no painterly texture. SHOT: [SHOT — A: full figure, the top of the head at about 10 percent of the frame height and the feet at about 90 percent, centered | B: head-and-shoulders close-up, the face filling about 45 percent of the frame width with both eyes between 38 and 42 percent of the frame height]. FRAME: [STORY FRAME — default: a tall narrow plain doorway in a dark plaster wall, pitch black inside, filling most of the frame height]. The ghost is alone and centered in this dark vertical opening; the camera is at eye level, a few degrees below the ghost's eye line, so it looms slightly. FIXED GHOST DNA, identical in every episode: an adult ghost, tall and emaciated, arms and fingers slightly too long for the body; a narrow skull-tight face with hard high cheekbones, deeply hollow cheeks, a thin straight nose bridge and a sharp jaw, the skull showing under thin skin; ash-grey corpse skin with a cold green-grey undertone and faint darker grey veins at the temples and neck; both eyes are deep black hollow sockets with no visible eyelids, each holding one tiny glowing white pinpoint pupil that stares straight into the lens (only in state S2 PASSING are the pinpoints replaced by pale grey unblinking irises with no glow); dry cracked colorless lips pressed shut in a thin flat line, no smile, no snarl, no teeth; long thin ash-grey fingers with long cracked black nails; the whole body dead still and rigid as a photograph. POSE AND DNA STATE, which overrides how much of the face shows and where the eyes look: [POSE & STATE — default S4 TRUE: facing the camera, face fully visible, hands hanging motionless at the sides]. WARDROBE SWAP: [STORY OUTFIT/PROP SWAP — apparent age, ethnicity and gender; outfit and its condition; hair; props; the story anomaly; one accent color and where it appears]. LIGHT: one cold motivated key light from above and slightly in front catches only the face, the hands and the edges of the outfit; a thin cold rim light separates the head and shoulders from the darkness; everything else falls to near-black, about 70 percent of the frame in deep shadow in #050608 charcoal black and #0B1622 midnight blue, with a faint low mist of #0D1F26 cold teal-black and #1B3A42 deep teal; the accent color appears only where the swap names it. Coherent adult anatomy, five fingers on each hand, two symmetrical sockets, no extra limbs. No blood and no wounds unless the swap names them. No religious symbols, no crosses, no prayer beads, no nun habit or wimple, no film or poster logos, no likeness of any existing film character. All characters are adults; no children and no animals appear. No text, no captions, no watermark.
```

### 2.7 Filled slots per episode

**EP-36 · GHOST-REF-A (the red bride)**

- `[SHOT]` A
- `[STORY FRAME]` default
- `[POSE & STATE]` S1 HIDDEN: facing the camera, the veil hiding her whole face except the two glowing white pinpoints in the deep shadow beneath it; her very long ashen fingers hang still; her bare grey feet hover a hand width above the floor with no shadow beneath them.
- `[STORY OUTFIT/PROP SWAP]` an adult South Asian bride ghost who looks about twenty-five, in a faded dusty old red bridal lehenga with tarnished gold embroidery and a heavy red dupatta pulled down over the face as a veil, its wide gold border hanging dead straight; brown rotting jasmine gajra bracelets on both wrists and no bangles; accent #7A0909 deep red and #8B0000 crimson only on the lehenga and dupatta, a small #C88A3B amber glint only on the tarnished gold; no blood.

**EP-37 · GHOST-REF-A (story canon) and GHOST-REF-B (final shot and IMG-19 only)**

- `[SHOT]` A for REF-A, B for REF-B
- `[STORY FRAME]` default
- `[POSE & STATE]` REF-A, S1 HIDDEN, back-turned: standing with her back to the camera, head level, the wet hair hanging down her back to the waist, hands hidden in the front folds of the sari; her bare ash-grey feet are turned fully backward at the ankles, so her toes and toenails point at the camera while her back faces it, with a dark twisted crease ringing each ankle; this reversed orientation is deliberate and consistent, never a drawing error.
- `[POSE & STATE]` REF-B, S1 HIDDEN, facing: facing the camera, the wet black hair hanging straight down over the whole face like a curtain; through one narrow parting two hollow black eye pits, each holding a tiny glowing white pinpoint, stare into the lens.
- `[STORY OUTFIT/PROP SWAP]` an adult Nepali woman ghost, slim, about the height of a grown man's chin, with very long straight wet black hair to her waist; a wet faded white cotton sari with a thin black border clinging to her legs, its pallu hanging down her back, water dripping from the hem; ash-grey skin; thin grey fingers with cracked black nails; no jewelry and no shawl; the sari in #CFC9BC faded off-white is the only pale mass in the frame; no blood.

**EP-38 · GHOST-REF-A (the stranger)**

- `[SHOT]` A
- `[STORY FRAME]` the closed glass rear door of a dark city bus at night, a steel pole at its back edge and a ceiling rail of grey fabric straps ending in white plastic rings above.
- `[POSE & STATE]` S2 PASSING: standing upright beside the pole, his right hand raised and locked around one white ring whose strap is pulled rigid sideways toward the door as if dragged by an impossible weight while the other straps hang slack; face to the camera; pale grey irises sunk deep in dark hollow sockets, lids that never blink, no glow; no breath vapor.
- `[STORY OUTFIT/PROP SWAP]` an adult Chinese man ghost who looks about seventy-five, frail, with gaunt ash-grey skin, sunken temples, thin white stubble and cracked colorless lips; a faded grey-blue padded cotton jacket buttoned to the throat, loose dark trousers and worn black cloth shoes; his right arm slightly longer than his left, the right shoulder hitched higher; frost on the knuckles of the strap hand; no accent color; no blood.

**EP-39 · GHOST-REF-A (the ground worker)**

- `[SHOT]` A
- `[STORY FRAME]` a night airfield in thick fog: a tall dark vertical gap between two banks of fog, with one short amber runway edge light on a thin stalk at his side.
- `[POSE & STATE]` S1 HIDDEN (muffled): facing the camera, the muffler covering his nose and mouth so only the sunken sockets and the two glowing white pinpoints show; his right arm raised overhead mid-wave with the wrist folded backward far past a natural angle; no shadow on the grass while the light's stalk throws one; fog drifting through his shins.
- `[STORY OUTFIT/PROP SWAP]` an adult Pakistani ground worker ghost, a tall gaunt man with ash-grey skin, sunken temples and thin damp black hair; a faded deep-red hand-knitted woollen muffler wound twice over his nose and mouth, one loose end hanging dead straight down his chest; a faded, grime-dulled yellow safety vest in #8E8A3C with two dull silver reflective bands, over a grey shalwar kameez and a dark brown sleeveless woollen sweater; black rubber boots caked with dry grey mud; long grey fingers with cracked black nails; accent #7A0909 only on the muffler and #3B2618 only on the sweater; no blood.

### 2.8 How to use GHOST-REF

1. Generate it before Agent 2 runs, in its own chat. Agent 2 uploads IMG_01 as its only reference (`send(output(folder, 1))` → `upload()` in `agent_2_chatgpt_image_gen.py`), and every IMG-01 in EP-36 to EP-39 shows the ghost small, veiled or turned away. Without a second reference, close-ups drift.
2. Add GHOST-REF as an extra Ingredient to every Vids clip in which the ghost is visible. Vids accepts up to 7 Ingredient images; the current clips use 2–3.
3. Reject a GHOST-REF if: the eyes are not white pinpoints (S2 excepted), the mouth is open, any religious symbol or nun habit appears, there is any logo or text, a hand has extra fingers, the accent colour leaks outside the outfit, or deep shadow falls under 60%.
4. Optional Agent 2 change, not made: attach GHOST-REF as a second reference on scenes that contain the ghost.

---

## 3. Timing, safe zones, camera, movement, transitions

### 3.1 Master timing (49–52 s)

| Time (s) | Phase | Must happen | Ghost | Edit and sound |
|---|---|---|---|---|
| 0.00 | Frame 0 | The ghost or its clue is already in frame. No fade-in, no title, no black | S1 or S2, small, still | Beds start at frame 0 with no fade-in. First transient ≤ 0.25 s. VO starts ≤ 0.10 s (trim ElevenLabs lead silence) |
| 0.00–3.00 | Scroll-stop | Ghost visible for at least 1.0 s inside the GREEN zone. One human face reacting in the Eye-Lock Zone. The warning line is under way | Still, or one anomaly move | Optional hook flicker, only if it reveals the ghost |
| 3.00–6.00 | Hook close | A second ghost beat: nearer, or it reacts (beckon, head turn, eye fix) | | HARD CUT at exactly 6.00 s |
| 6.00–15.00 | Unease | Place, time, stakes. Ghost-free stretches ≤ 8.5 s | | At most one Dark Fade, only at a change of location or time |
| 15.00–38.00 | Psychological trap | First in-story sighting by about 15 s. A "tell" (no shadow, no breath, no blink, impossible strap) by about 20 s. MID SHOCK at 25–32 s (49–62% of runtime; the trailers put theirs at 49–68%). A proximity ladder in identical framing | S1 → S3 | F-REVEAL on sightings. HIT_MID on the mid shock |
| 38.00–T | Climax | Peak-proximity hit at 39–46 s. False relief ≤ 4 s. Final line | | HIT_MID_B on the peak |
| T−2.5 → T | Drain | Beds drain under the final line; the VO stays dry and on top | | DRAIN |
| T → T+1.20 | Hold | No VO. The picture holds or pushes in by up to 8%. The last 2 f of the hold are F-FINAL's leading black | | Room tone at −52 to −58 dBFS |
| T+1.20 | Final sting | EYE-LOCK: the ghost, or the possessed human, looks into the lens | M3 | STING_FINAL attack on this frame |
| T+1.20 → T+1.825 | F-FINAL tail (15 f) | 3 f lock · 2 f black · 7 f lock · 3 f black. Face inside the Eye-Lock Zone | | Sting tail; 3 ms fade at the loop seam |
| T+1.825 | END | END ≤ 52.00 s, then the loop to frame 0 | | |

T ≤ 50.17 s. With T = 50.00 s, all four episodes end at 51.83 s.

### 3.2 Safe zones on 1080×1920

Sources: Google's vertical-video safe area (clear area x 48–888, y 288–1248) and Meta's Reels margins (14% top, 35% bottom, 6% each side, plus a lower-right block 21% wide and 40% tall). The lock takes the overlap of both.

| Zone | Pixels | Allowed |
|---|---|---|
| RED | y 0–200 · y 1500–1920 · x 888–1080 for y 860–1920 | Atmosphere only. Never a face, eye, hand, clue or text |
| AMBER | y 200–290 · y 1248–1500 · x 0–65 | Bodies, props already established, secondary faces |
| GREEN (key clue) | x 65–888, y 290–1248 | The ghost, the clue, the reacting face |
| EYE-LOCK ZONE | x 140–820, y 480–1100; eyes at y 700–900 in close-ups | Ghost eyes at every reveal and at the final sting |
| Top Yellow Banner (video and IMG-19) | Band y 115–307 (6–16%), text inside x 160–920 | The four thumbnail prompts currently use 6–16% (EP-36), 0–15% (EP-37, EP-39) and 0–10% (EP-38). Lock 6–16% for all |
| Burned-in captions, if used | y 1080–1248, x 65–888 | |

In every IMG prompt, replace the "central 80 percent ... bottom 12 percent" sentence (its wording differs slightly per file; EP-36's is "Keep faces, eyes, hands and the key clue inside the central 80% of the frame and keep the bottom 12% free of key detail.") with:

```
Keep every face, eye, hand and story clue between 15 and 65 percent of the frame height and out of the right-hand 18 percent of the frame; keep the ghost's eyes between 25 and 57 percent of the frame height; the bottom 22 percent holds only floor, road or darkness.
```

### 3.3 Camera grammar

| Stage | Angle | Camera move | Ghost size | Ghost position |
|---|---|---|---|---|
| Before the reveal | Eye level, or over-the-shoulder / high angle on the victim | Locked, or a push-in of up to 5% of the frame per second | Absent, or under 10% of frame height | A dark void at the vanishing point or inside the frame-within-frame |
| Reveal | Eye level, square to the frame-within-frame | Locked. Only the light or the ghost changes | 10–25% of frame height | Centred in the vertical opening, inside GREEN |
| Ladder | Identical framing at every step | Locked | 25% → 40% → 55% and up | Same opening |
| Peak | Close-up, frontal, camera 5–10° below the ghost's eye line | Locked, or a push-in of up to 8% during the hold | Face 40–60% of frame width | Eyes at y 700–900 |
| After | Smash to black (2–4 f) or hard cut to the victim's eyes | | | |

- Never shoot the ghost from a high angle.
- Dutch tilt ≤ 10°, only on flight or jolt beats.
- Native vertical frames: EP-36 rear-view mirror, side mirror and open passenger window · EP-37 the one-person-wide footpath between railing and barricades, with lamp pools as distance markers · EP-38 the glass rear door with its pole and strap line, and the black window glass · EP-39 the left windshield with the runway light as the fixed marker, and the cockpit window as the final "lamp".

### 3.4 Movement for Google Vids

| Code | Move | Prompt wording | Timing |
|---|---|---|---|
| M0 | Still (default) | "stands perfectly still like a photograph" | Whole clip |
| M1 | Emerge | "the light slowly rises on her face" or "she is revealed as the lamp brightens"; never "walks out" | 12–24 f |
| M2 | Tilt | "her head tilts about 15 degrees to one side and stops dead" | 24–36 f, then hold |
| M3 | Eye-lock | "at X.XXs the pinpoint eyes snap to the lens and stay fixed, unblinking" | 2–3 f snap, then a hold of at least 36 f (inside F-FINAL the edit cuts it shorter) |
| M4 | Hand | "the long black-nailed fingers curl slowly, one joint at a time" | 36–48 f |
| M5 | Anomaly move | "glides back first at a slow constant speed, toe first, head level, no bobbing" or "hovers a hand width above the ground without bobbing" | Per beat |
| M6 | Position jump | "on the blink she is suddenly one lamp closer; she is never seen moving" | Generated as two states, joined on a cut or a flicker |
| M7 | Lunge | Reserved. Not used in EP-36 to EP-39 | 6–10 f, then black |

Forbidden: normal walking toward the camera, running, an open-mouth roar, an unhinging jaw, spider crawl, head spin, a bobbing float, red or yellow glowing eyes, smoke-dissolve effects, sparkles.

**Ghost Exception.** Paste this right after the `Style:` line of every VID prompt that shows a ghost or a possessed human:

```
Ghost exception: the natural blinking, breathing and body movement above apply to living characters only. The ghost, and any character after the beat that says they stop blinking, never blinks, never breathes and never sways or shifts weight; hair, veil and clothes on them stay still even when wind or the vehicle moves everything else; they move only at the exact times in the beats, at a slow constant speed, and between shots they change position without ever being seen walking, unless a beat says they become human.
```

### 3.5 Transitions

| Type | Use | Frames at 24 fps | Rules |
|---|---|---|---|
| Hard cut | Default: every shock, every hook boundary | 0 | Keep every Hard Cut already in the files |
| Dissolve | Only where a file already specifies one | As written | Unchanged |
| Dark Fade (DF) | A change of location or time | 6 f out + 2 f black + 6 f in = 14 f (0.58 s). One long DF at most: 8 + 4 + 8 = 20 f | At most 2 per Short. Never inside 0–6.00 s. Never in the 3 s before the final sting. The VO is not faded. Beds dip −6 dB. WHOOSH_DARK peaks on the black |
| F-REVEAL | A ghost sighting or position jump | f1–2 black · f3–4 "lamp off" (the reveal frame graded to 15–20%) · f5–6 the reveal frame at 100%, hit here · hold | 1 flash |
| F-STROBE | A motivated light flicker (lamp, brake light, tube, beacon) | Lit 3 f · dark 2 f · lit 3 f (ghost now present or closer, hit here) · dark 2 f · lit hold | 2 flashes. If the flickering area covers more than 25% of the screen and is saturated red, use a single pulse |
| F-FINAL | The final sting | f1–2 black (the end of the hold) · f3–5 eye-lock frame (STING attack on f3 = T + 1.20 s) · f6–7 black · f8–14 eye-lock hold · f15–17 black, then the loop | 2 flashes |
| Smash-flash | Right before a mid-shock frame | 2 f black | 1 flash |

Caps: at most 4 flicker events (F-REVEAL, F-STROBE, F-FINAL) per Short, at least 2 s apart. Smash-flashes and the final black do not count toward the 4 but do count toward the flash limit: never more than 3 flashes in any 24-frame window, and no regular strobing. Check every export with a photosensitivity analyser such as [PEAT](https://trace.umd.edu/peat/) before upload. The limit follows [Ofcom's flashing-images guidance](https://www.ofcom.org.uk/siteassets/resources/documents/tv-radio-and-on-demand/broadcast-guidance/gn_flash.pdf) and [WCAG 2.3](https://www.w3.org/WAI/WCAG21/Understanding/three-flashes.html).

---

## 4. Sound

### 4.1 Measured basis

See §1.1. In short: integrated −13.0 to −14.2 LUFS, sample peaks near 0 dBFS, hits at −4.5 to −5.3 dBFS (30 ms RMS) that rise 29–53 dB in under 80 ms, and before each hit a 2.4–2.8 s drain into 0.6–1.5 s of near-silence at −49 to −61 dBFS.

### 4.2 DRAIN → HOLD → HIT (replaces "1.5–2.5 s dead silence")

| Step | Duration | Level | Notes |
|---|---|---|---|
| DRAIN | 2.0–2.5 s, under the final line | Beds, drones and Foley fall 25–35 dB on a log curve | The VO stays dry and on top. Trailers: 2.4–2.8 s and 35–45 dB |
| HOLD | 1.20 s (minimum 1.00 s) | Room tone only, −52 to −58 dBFS RMS. Never digital zero | Trailers: 0.6–1.5 s at −49 to −61 dBFS |
| LEAD-IN (optional) | 0.20–0.40 s | Reverse swell rising to about −20 dBFS | As in *The Nun II*'s final scare |
| HIT | Attack under 10 ms | Peak at the −1.0 dBTP limiter, at least 45 dB above the hold floor | Trailers: rises of 29–53 dB |

Mid shocks: the beds drain for 1.0–1.5 s before the hit; the VO keeps going; there is no VO gap.

### 4.3 Raw AI clip audio: muted, no exceptions

1. Mute the audio of every Google Vids clip in the final mix (disable the track or set the clip gain to −∞).
2. Before muting, play each clip once. Drop a marker on every Foley event its prompt lists (the `Audio:` line of each VID gives the times), and log anything unexpected, such as voices or music.
3. Rebuild every listed event from the manual pack at its marker, within ±1 frame.

Why: the generated track can contain speech-like sounds despite the "no voice" order; its level changes from clip to clip; trimmed and dissolved clips leave audio seams; and doubling it under manual SFX causes flamming. The Hindi VO must be the only voice.

### 4.4 Manual SFX pack

**Licences.** Allowed: [Pixabay](https://pixabay.com/service/faq/) (commercial use, no credit needed), Freesound filtered to CC0 only, and [Sonniss GDC bundles](https://sonniss.com/gdc-bundle-license/) (commercial use, no credit; no resale of the raw files). Not allowed: the [BBC Sound Effects archive](https://sound-effects.bbcrewind.co.uk/licensing) (its RemArc licence covers personal, educational and research use only), trailer rips, any music track, and "free SFX" re-uploads on YouTube. Keep a log per file: name, source URL, licence, download date.

**Format.** WAV, 48 kHz, 24-bit. Name files `WG_<ID>_<variant>.wav` for the core pack and `E36_<ID>.wav` and so on for episode Foley.

**Core pack (every episode)**

| ID | Sound | Length | Used for | Search terms |
|---|---|---|---|---|
| STING_FINAL (A, B, C) | Layered hit: 35–60 Hz sub boom + 120–250 Hz body + metallic screech or string cluster at 2–5 kHz | 1.5–3 s tail | Final eye-lock | "horror impact", "cinematic boom horror", "string stab horror" |
| HIT_MID (A, B) | Shorter hit with a body layer | 0.8–1.5 s | Mid shock, peak proximity | "horror hit", "dark impact" |
| HIT_SOFT (A, B, C) | Low thump with air | 0.4–0.8 s | Sightings, ladder steps | "low thud", "soft impact" |
| SUBDROP | 40–60 Hz drop | 1–2 s | Under HIT_MID and STING | "sub drop" |
| REV_SWELL (A, B) | Reverse cymbal or reversed reverb | 0.2–0.5 s | Optional lead-in | "reverse swell", "reverse cymbal" |
| DRONE_LOW (A, B) | Evolving low drone with 200–400 Hz harmonics, because phones cannot play the fundamental | 60 s loop | Tension bed | "dark ambient drone", "horror drone" |
| DRONE_HIGH | Thin glassy whine at 6–9 kHz | 30 s loop | "Tells" (no breath, no blink) | "high tone drone", "glass harmonic" |
| ELEC_FLICKER (A, B) | Fluorescent or sodium-lamp buzz with relay ticks | 1–3 s | F-STROBE frames | "fluorescent flicker", "light buzz" |
| ELEC_SNAP | Single electric snap | 0.1–0.2 s | F-REVEAL lit frame | "electric snap", "spark" |
| WHOOSH_DARK | Low, soft whoosh | 0.5–0.8 s | Dark Fade | "dark whoosh" |
| ROOMTONE_CAR, _FOOTPATH, _BUS, _COCKPIT, _AIRFIELD | Car interior at night · footpath by a pond at night · bus cabin at night · airliner cockpit at idle · airfield in fog at night | 60 s each | Beds and the HOLD floor | "car interior ambience", "night city ambience distant", "bus interior ambience", "cockpit ambience", "airport night ambience" |

**Episode Foley.** These replace the AI Foley that each VID prompt lists; times are in §5.

| EP | Files |
|---|---|
| 36 | BANGLE_CLINK, BANGLE_RATTLE, TIRE_GRAVEL, LEAVES_ASPHALT, BRAKE_SQUEAL (3 variants), SPEEDBUMP_THUMP (front, rear), GRAVEL_SPRAY, DRY_FLOWER_CRUMBLE, PETAL_TAP, NAIL_CLICK_SCRAPE_GLASS, LAMP_BUZZ |
| 37 | FLIPFLOP_RUN, FLIPFLOP_WALK, FLIPFLOP_STOP, FLIPFLOP_DRAG_BACKWARD, WET_TOE_TAP, WET_TOE_PRESS, TARP_RUSTLE, TARP_FLAP, KETTLE_LID, PHONE_VIBRATE, INHALER_CLICK, WATER_DRIP, WET_CLOTH_THUD, TOE_PRESS_RUBBER, SODIUM_LAMP_BUZZ |
| 38 | RING_HANDLES_KNOCK, STRAP_CREAK, STRAP_JERK_CREAK, NYLON_SQUEEZE, LEAVES_SCRAPE, FINGER_SQUEAK_POLE, JACKET_RUSTLE, SEAT_CREAK, FROST_CRACKLE, HANDLES_CLATTER, SLEEVE_THUMP, DOOR_FOLD_HISS, DOOR_SEAL_THUD, BODY_THUMP, RING_GRAB_CLICK, CLOTH_SCUFF_STEP, TUBE_BUZZ |
| 39 | HARNESS_RATTLE, FABRIC_THUMP, WINDSOCK_FLAP, PTT_CLICK, CARDS_CLACK, SEAT_CREAK, SLEEVE_RUSTLE, SEAT_THUMP, FROST_CRACKLE, KNUCKLE_KNOCK_GLASS, BINOCULARS_CLACK, BOOTS_SCRAPE_METAL |

### 4.5 Mix hierarchy (measured on the master, after the limiter)

| Layer | Target | Notes |
|---|---|---|
| STING_FINAL | Peaks at the −1.0 dBTP ceiling; momentary (400 ms) −7 to −9 LUFS | At least 45 dB above the hold floor |
| HIT_MID | Peaks −3 to −5 dBFS; momentary −10 to −12 LUFS | |
| HIT_SOFT | Peaks −8 to −12 dBFS | |
| Hindi VO | Short-term −14 to −15 LUFS; peaks ≤ −4 dBFS | The anchor. Only STING_FINAL and HIT_MID go above it |
| ELEC flicker | Peaks −12 to −16 dBFS | Frame-synced, ±1 f |
| Foley one-shots | Peaks −14 to −20 dBFS | 8–12 dB under VO peaks |
| WHOOSH_DARK | Peaks −16 to −20 dBFS | |
| Drone bed | Short-term −30 to −26 LUFS; at most −22 LUFS just before the drain | Ducked 4 dB under the VO |
| Room tone and ambience | Short-term −34 to −30 LUFS under the VO | |
| HOLD floor | −52 to −58 dBFS RMS | Never −∞ |
| Raw AI clip audio | Muted | Sync reference only |

Master: integrated −14.0 LUFS (±0.5), true peak ≤ −1.0 dBTP, LRA 7–11 LU. The trailers measured 10.8–19.4 LU, but they carry music and no narration. YouTube turns loud uploads down to about −14 LUFS and does not turn quiet ones up, so a mix below −15 LUFS simply plays quieter than the next Short.

### 4.6 Master chain and QC

1. VO bus: high-pass at 80 Hz; de-ess at 5–8 kHz; 3:1 compression with 3–5 dB of gain reduction. The VO stem alone sits near −15 LUFS integrated.
2. Beds bus: sidechain-ducked by the VO by 4 dB (attack 20 ms, release 250 ms), with a 3 dB dip at 1–4 kHz so Hindi consonants stay clear.
3. Hits bus: leave the attack uncompressed. Every sting needs its 120–250 Hz body and 2–5 kHz crack, because phone speakers drop most of what is below about 150 Hz.
4. Master: true-peak limiter at a −1.0 dBTP ceiling, then gain to −14.0 LUFS integrated.
5. Export: 1080×1920, 24 fps, H.264 High at 16–20 Mbps, AAC 48 kHz at 320 kbps.
6. QC log per episode: integrated loudness, true peak and LRA (`ffmpeg -i EP.mp4 -af ebur128=peak=true -f null -`, or Youlean Loudness Meter); mono fold-down (sting and VO survive); phone speaker at 50% volume (VO clear over the drone, sting lands without sub); HOLD floor is not digital zero; no click at the loop seam; photosensitivity check passed.

---

## 5. Episode locks

All times are the files' EST values. After the real VO recording, move each beat to the matching word onset (±1 f) and keep 0.00 s and 6.00 s fixed. Columns: **t** = global time in seconds.

### 5.1 EP-36 · कारसाज की लाल दुल्हन · KARSAZ KI DULHAN

Source: `productions/STORY_36_Karsaz_ki_Laal_Dulhan.md` (`main`, `f147838`). VO 592 characters, T = 50.00 s EST, END 51.83 s.

**Ghost (locked, from the file):** a tall, emaciated bride ghost in a faded dusty old red bridal lehenga with tarnished gold embroidery, and a heavy red dupatta worn as a veil whose wide gold border hangs dead straight in the wind. Very long ashen grey fingers with long black nails. Brown rotting jasmine gajra on both wrists. Bare grey feet hovering a hand width above the ground, no shadow. Under the veil, two glowing white pinpoints. No blood, no wounds, never inside the car.

**States:** S1 (0.00–18.33) → S3, Sana's borrowed face (18.33) → S3 leak: the left eye becomes a black socket with one white pinpoint, a grey mole trail, a one-sided lip pull (27.30, and at the bumper at 39.61) → the possession passes to Sana: she stops blinking, her gajra wilts, her mole crawls (46.52 onward) → Sana's eye-lock (51.20).

| t | Beat | Who, state | Camera | Edit | Sound |
|---|---|---|---|---|---|
| 0.00 | Hook: the red bride already stands far back in the rear-view mirror, still | Bride S1 | Eye-level driver POV; mirror top-centre with its top edge at y ≥ 230 | — | ROOMTONE_CAR + DRONE_LOW from frame 0; BANGLE_CLINK 0.20 |
| 4.70–5.20 | Sana's bangles tremble on the window frame | | Tight close-up on Sana and the side mirror | In-clip cut at 4.46 | BANGLE_RATTLE |
| 5.00 | The bride beckons in the side mirror | S1, M4 | Same | — | HIT_SOFT_A, very low (−14 dBFS) |
| 6.00 | Hook ends | | High angle over the gate | HARD CUT | TIRE_GRAVEL 6.30–7.80 |
| 11.44 | Karsaz to Dalmia Road | | | DARK FADE 14 f, replacing the 0.40 s dissolve | WHOOSH_DARK; beds −6 dB |
| 14.34 | The headlights reach the lamp post: she is there | S1 | Eye-level POV, lamp post frame-left inside GREEN | F-STROBE on the lamp, 2 pulses | ELEC_FLICKER + LAMP_BUZZ |
| 14.84 | She raises an arm to flag a ride | S1 | Same | — | HIT_SOFT_B; LEAVES_ASPHALT 15.04–15.84 |
| 18.33 | The veil slides back by itself: Sana's face | S3 | Medium close-up through the window | — | DRONE_HIGH enters; no hit |
| 20.43–21.03 | Anwar brakes | | Low angle from the footwell | — | BRAKE_SQUEAL, TIRE_GRAVEL |
| 23.40–23.95 | The rotten gajra crumbles; petals fall on the seat | | | — | DRY_FLOWER_CRUMBLE, PETAL_TAP; beds then drain to room tone |
| 26.10 | The mole starts to crawl | S3 | Extreme close-up, still | — | Silence |
| 27.30 | MID SHOCK: the mole slips into her eye; socket and pinpoint | S3 leak | Extreme close-up | Smash-flash 2 f just before the pinpoint lights | HIT_MID_A + SUBDROP |
| 28.34 | Anwar flees | | From the rear seat, Dutch tilt ≤ 10° | HARD CUT | GRAVEL_SPRAY 28.54–28.94 |
| 31.04 | Speed breaker 1: the brake lights flare | | Low at bumper height | — | BRAKE_SQUEAL 31.04–31.44; SPEEDBUMP_THUMP 31.19 and 31.39 |
| 33.78 | MIRROR 1: far back, under the lamp post | S1 | Static mirror close-up; this framing repeats exactly for all three mirrors | HARD CUT | HIT_SOFT_A, low |
| 37.23 | MIRROR 2: under the bus stop, nearer | S1 | Identical | F-STROBE inside the mirror only, a single red pulse | BRAKE_SQUEAL 37.23–37.40; SPEEDBUMP_THUMP 37.28 and 37.40; HIT_SOFT_C; then silence to 39.21 |
| 39.61 | MIRROR 3, PEAK: her face fills the rear window behind the bumper; her nails strike the glass | S3 leak | Identical | F-STROBE inside the mirror, at most 2 red pulses | SPEEDBUMP_THUMP + HIT_MID_B; NAIL_CLICK_SCRAPE_GLASS 39.66–39.96 |
| 40.66–41.31 | The in-laws' gate: the car stops, the mirror is empty (false relief) | None | Medium-wide interior | In-clip cut at 40.66 | Drone out; room tone and the hum of the wedding lights |
| 44.68 | Sana walks out smiling | Sana | Driver POV | HARD CUT at 44.48 | |
| 46.78 | Her bangles clink on the window frame; her gajra is brown and wilted | Sana (tell) | Across the passenger seat, the same framing as the lamp-post window | — | BANGLE_CLINK, dry and close |
| 47.08 | Her own mole begins to crawl | Sana S3 | Same; a slow push-in starts | — | DRONE_HIGH, very low |
| 47.5–50.00 | Final line | | | — | DRAIN |
| 50.00–51.20 | HOLD: fixed smile, the mole creeping, Anwar frozen | | Push in to a close-up: face 40–45% of frame width, eyes at y 700–900 | — | Room tone at −55 dBFS |
| 51.20 | FINAL: Sana's eyes snap to the lens | Sana, M3 | Close-up, frontal | F-FINAL | STING_FINAL_A (optional REV_SWELL from 51.00) |
| 51.70 | | | | 3 f black | Sting tail out with a 3 ms fade |
| 51.83 | END, loop to frame 0 | | | | |

**Patches to `STORY_36` (not applied yet):**

1. VID-02 → VID-03: change "Dissolve, est. overlap 0.40s" to "Dark Fade 14 frames (6/2/6) centred on 11.44 s". The existing handles stay.
2. VID-09: add a tail beat. *From 5.52s to 7.27s: hold the window framing and push in slowly to a close-up of Sana's face; the mole keeps creeping toward her left eye; at 6.72s her eyes snap to the lens and lock, unblinking; hold to 7.27s.* Net length goes from 5.52 s to 7.27 s. Out becomes "F-FINAL, 3-frame black, loop".
3. IMG-18 and IMG-09: Anwar sits in the right foreground, under the button rail. Keep him as a dark, non-key profile and put Sana's eyes and mole inside the Eye-Lock Zone.
4. Add the Ghost Exception to VID-01, 03, 04, 05, 07 and 08, and to VID-09 for Sana once she stops blinking.
5. Swap in the safe-zone sentence (§3.2) in all 19 IMG prompts.
6. Header: change "Hard Maximum Voice Duration: 53.0s" to "VO end ≤ 50.17 s".

Rejected from the brief: a ghost in the backseat; a bloody hand on the steering wheel.

### 5.2 EP-37 · रानीपोखरी की किचकंडी · PEETH FERI AURAT

Source: `productions/STORY_37_Ranipokhari_ki_Kichkandi.md` (`main`, `9485922`). VO 591 characters, T = 50.00 s EST, END 51.83 s.

**Ghost (locked; white per your instruction):** an adult woman ghost, slim, about the height of his chin. Very long straight wet black hair down her back to the waist. A **wet faded white cotton sari** with a thin black border clinging to her legs, the pallu down her back, water dripping from the hem. Ash-grey skin; thin grey fingers with cracked black nails. Bare ash-grey feet turned fully backward at the ankles, with a dark twisted crease at each ankle. Back-turned for the whole story. Her face appears once: at the final sting, behind the hair, with two hollow black eye pits each holding a white pinpoint. No shawl, no ochre. No blood.

**States:** S1 throughout. The anomaly carries the fear: the reversed feet, the back-first approach and Baba's topi in her fingers.

| t | Beat | Who, state | Camera | Edit | Sound |
|---|---|---|---|---|---|
| 0.00 | Hook: under the third lamp she glides one toe-first step back; her toe tips flash under the hem at 0.40 | S1 back-turned, M5 | Over the shoulder behind the running son | — | FLIPFLOP_RUN 0.00–1.20; WET_TOE_TAP + HIT_SOFT_A, low, at 0.40 |
| 1.29 | The tea seller's warning; the son stops at 1.60 | S1, distant | Medium shot | In-clip cut | TARP_RUSTLE 1.40–1.80; KETTLE_LID 1.55 |
| 6.00 | Ranipokhari at night | S1, small | High-angle establishing shot, slow push-in | HARD CUT | TARP_FLAP 8.40–8.70 |
| 10.20 | The phone buzzes; Baba's photo with the topi | | Extreme close-up | In-clip cut at 9.72 | PHONE_VIBRATE 10.20–10.50 |
| 13.01 | He checks the inhaler cap | | Extreme close-up on the fist | Smooth join at 11.91 (file) | INHALER_CLICK 13.01–13.11 |
| 14.45 | The footpath is one person wide; she fills it three lamps ahead | S1 | High angle; the footpath runs up the frame like a corridor | In-clip cut | Silence |
| 17.70 | He steps onto the slab behind her | | Eye level from two steps behind, head to heels | HARD CUT at 17.40 | FLIPFLOP_WALK at 17.70 and 18.30, then 19.60–21.40 |
| 19.26 | False relief | | Three-quarter profile | In-clip cut | |
| 22.38 | PROXIMITY 1: one lamp away | S1, M6 | Identical two-steps-behind framing | HARD CUT + F-REVEAL ("lamp off" frames) | ELEC_FLICKER + SODIUM_LAMP_BUZZ + HIT_SOFT_B; FLIPFLOP_STOP 22.88 |
| 24.78–25.98 | Cold damp mist; his hand goes to his neck; a breath puff | | Close-up profile | In-clip cut at 24.50 | DRONE_HIGH enters |
| 27.70 | Under the next lamp: her back and knees face away | S1 | Eye level, slow tilt down | Dissolve 0.30 s (file) | |
| 30.49 | MID SHOCK: the reversed feet, toes pointing at him | Anomaly | Ground-level extreme close-up; feet centred at y 700–1150 | Smash-flash 2 f | HIT_MID_A + SUBDROP; WET_TOE_PRESS 31.30 |
| 33.41, 34.21, 35.01 | Back-first, toe-first steps toward him | S1, M5 | Side view at waist height; the son's face at x ≤ 880 | HARD CUT at 33.11 | WET_TOE_TAP ×3 |
| 35.81 | PROXIMITY 2: an arm's length away | S1 | Same | — | HIT_SOFT_C |
| 36.07 | Push past her hair toward the lit window of his lane | | From just behind her head | In-clip cut | Silence |
| 38.24 | Her arm drops: Baba's topi in her fingers | Prop | Close-up at her hip | HARD CUT at 37.84 | SUBDROP, soft; WATER_DRIP 39.44 |
| 40.37 | High angle: lane mouth, her heels, her toes, the son | | High angle, slow push-in | In-clip cut | Silence; the beds stay off from here |
| 45.95 | PEAK: her back presses flat against his chest (on "सटी") | Contact | Full-length side view | HARD CUT at 43.75 | WET_CLOTH_THUD + HIT_MID_B |
| 46.95 | Her toes step onto his toes | | Same | | TOE_PRESS_RUBBER |
| 47.85–49.85 | She drives him backward | | Wide high angle, the lit window small at the top | In-clip cut at 47.72 | FLIPFLOP_DRAG_BACKWARD, stopping dead at 49.85 |
| 47.7–50.00 | Final line | | | | Beds already off since 40.37; only the drag scrape, which stops dead at 49.85 |
| 50.00–51.20 | HOLD: the drag has stopped; both stand still | | Wide high angle holds | | Room tone at −55 dBFS |
| 51.20 | FINAL: reverse angle from the mouth of his lane. Her hair-veiled face, two hollow black eye pits with white pinpoints locked on the lens; the son's terrified face above her head | S1 eye pits, M3 | Eye level, frontal; her eyes at y 700–900 | F-FINAL | STING_FINAL_B |
| 51.70–51.83 | 3 f black, then the loop | | | | |

**Patches to `STORY_37` (not applied yet):**

1. Sari: change "wet faded maroon cotton sari" to "wet faded white cotton sari" everywhere (34 mentions of maroon). In the palette line, change "#7A0909 deep blood red used only as the faded maroon of the sari" to "#CFC9BC faded off-white used only for the sari". In IMG-19, replace the "3 to 8 percent red from the #7A0909 faded maroon sari" balance with "10 to 15 percent pale mass from the #CFC9BC wet white sari".
2. Change "her face never appears" to "her face appears only at the final sting (VID-09 tail) and on IMG-19, hidden behind wet hair, two hollow black eye pits with tiny white pinpoints visible through one parting".
3. VID-09: add a tail beat. *From 6.25s to 8.00s: hold the wide high angle, both of them still, until 7.45s; at 7.45s cut inside the clip to eye level at the mouth of his lane facing them: her face hidden behind the wet hair with two hollow black eye pits staring into the lens through one parting, the son's terrified face above her head, both small and still under the amber lamps; hold to 8.00s.* Net length goes from 6.25 s to 8.00 s. Add GHOST-REF-B as an Ingredient.
4. Add the Ghost Exception to all nine VIDs.
5. Safe zone: IMG-01 moves the inhaler fist from the lower right to the lower-left third at y ≤ 1450. IMG-06 lifts the son from "near the bottom of the frame" to y ≤ 1350. IMG-12 centres the feet at y 700–1150. IMG-13 keeps the son's face at x ≤ 880 instead of "at the right edge".
6. IMG-19: white sari, eye pits glimpsed through a parting, banner at 6–16% (the file says 0–15%).
7. Header: change the VO maximum as in §5.1.

Rejected from Gemini: the ochre shawl. The ghost wears no shawl; the brown wool shawl is the tea seller's.

### 5.3 EP-38 · बीजिंग की आखिरी बस 375 · LAST BUS 375

Source: `productions/STORY_38_Beijing_ki_Aakhiri_Bus_375.md` (`main`, `ce64980`). VO 594 characters, T = 50.00 s EST, END 51.83 s.

**Ghost (locked, from the file):** the stranger, a frail Chinese man who looks about 75, with gaunt ash-grey skin, sunken temples, thin white stubble, dark hollow eye sockets holding pale grey irises that never blink, and cracked colourless lips. A faded grey-blue padded cotton jacket buttoned to the throat, loose dark trousers. His right arm is slightly longer, the right shoulder hitched higher, frost on the knuckles, and his strap is pulled rigid sideways while every other strap swings. He stands and never sits. Present-day bus. No blood.

**States:** S2 throughout. Tells: the taut strap (0.00), no breath vapor (19.54), no sway when braking (22.15), the position jump (25.60). Transfer at 41.23. At 44.28 the stranger turns human (breath, a blink) and the commuter becomes S2.

| t | Beat | Who, state | Camera | Edit | Sound |
|---|---|---|---|---|---|
| 0.00 | Hook: every strap swings, his stays rigid | S2 | Eye-level wide from the aisle toward the rear; the rear door and pole make the tall frame | — | RING_HANDLES_KNOCK 0.00–1.60; STRAP_CREAK 2.10–2.40 |
| 2.79 | The nurse grips the commuter's wrist and gives the warning; the stranger turns his head, eyes fixed on the orange seat | S2, eye fix | Tight three-quarter two-shot, with the stranger in the gap between their heads | In-clip cut | NYLON_SQUEEZE 2.95–3.15 |
| 6.00 | Bus 375 on the night road | Silhouette | Exterior | HARD CUT | LEAVES_SCRAPE 6.30–8.60 |
| 8.94 | He sags at the pole, about to fall | S2 | Medium shot at standing eye level | In-clip cut | FINGER_SQUEAK_POLE 9.60–9.80; JACKET_RUSTLE 10.00–10.60 |
| 11.38 | His eyes are fixed on the orange seat | S2 eyes | Static extreme close-up, eyes at y 700–900 | HARD CUT | Silence |
| 14.08 | The commuter rises; the nurse stops him | | Two-shot | In-clip cut | SEAT_CREAK 14.28; NYLON_SQUEEZE 14.78–15.18; SEAT_CREAK 15.98 |
| 16.77 | Frost spreads; human breath turns to vapor | | Close-up with black glass above | Dissolve 0.50 s (file) | FROST_CRACKLE 16.77–18.57 |
| 19.54 | TELL: no vapor from his lips; the tube above him flickers | S2 | Medium close-up at standing eye level | In-clip cut | DRONE_HIGH enters; TUBE_BUZZ |
| 22.15 | Hard brake: everyone lurches, he does not | S2 | Static wide | HARD CUT | HANDLES_CLATTER 22.35–23.35; SLEEVE_THUMP 22.50–22.75 |
| ≈25.60 | MID SHOCK: the commuter blinks, and the stranger is one pole closer, bending over him (bind to the end of "पलक झपकी,") | S2, M6 | Over the shoulder from beside the commuter; the stranger's face in the Eye-Lock Zone | F-REVEAL, with the blink as the black frames | ELEC_SNAP + HIT_MID_A |
| 27.71 | The stop: the nurse, outside, says "उतरो!" | | From the orange seat through the open door | HARD CUT | DOOR_FOLD_HISS 27.71–28.31; LEAVES_SCRAPE 28.51–30.11 |
| 30.40 | Hesitation | | Face close-up | In-clip cut | Silence |
| 36.02 | The stranger falls on the commuter | S2, contact | Low angle from seat height | HARD CUT at 33.17 | BODY_THUMP + HIT_SOFT_C |
| 36.47 | The commuter's hand closes on the ring: "बैठ जाइए" | | Tight two-shot at the rear door | In-clip cut at 36.12 | RING_GRAB_CLICK |
| 41.23 | PEAK: the strap jerks taut in the commuter's fist; the load has passed to him | Transfer | Static extreme close-up on the fist | HARD CUT at 38.73 | STRAP_JERK_CREAK + HIT_MID_B; FROST_CRACKLE 41.43–41.67 |
| 41.67 | The stranger straightens and steps off | | Low wide; the empty orange seat at y 900–1250 | In-clip cut | CLOTH_SCUFF_STEP 42.73 |
| 44.28 | Outside, his breath steams and he blinks; the commuter's reflection has no vapor | Human / commuter S2 | Through the closed door glass | Dissolve 0.40 s (file) | DOOR_SEAL_THUD 44.28–44.48 |
| 47.22 | Final line: अब बस में पीछे खड़ा आदमी मैं हूं। | Commuter S2 | Wide, mirroring the opening | In-clip cut | RING_HANDLES_KNOCK 47.48–49.48; STRAP_CREAK 49.58–49.88; DRAIN |
| 50.00–51.20 | HOLD: the straps settle, his stays rigid | | Slow push-in toward him | | Room tone at −55 dBFS, TUBE_BUZZ at −50 dBFS |
| 51.20 | FINAL: the tube above him cuts out and back; in the light, his ash-grey face and pale unblinking eyes are locked on the lens | Commuter S2, M3 | Pushed-in wide; his eyes at y 600–900 | F-FINAL, motivated by the tube | ELEC_SNAP + STING_FINAL_C |
| 51.70–51.83 | 3 f black, then the loop to the identical opening frame | | | | |

**Patches to `STORY_38` (not applied yet):**

1. VID-09: add a tail beat. *From 5.72s to 7.47s: hold the mirrored wide and push in slowly toward the commuter; at 6.92s the tube above him blinks off and on and his pale unblinking eyes lock on the lens; hold to 7.47s.* Net length goes from 5.72 s to 7.47 s.
2. Add the Ghost Exception to VID-01 to VID-08 for the stranger (its "unless a beat says they become human" clause covers VID-09 beat 1), and to VID-09 for the commuter.
3. Safe zone: IMG-16 lifts the empty seat from "the lower middle of the frame above the bottom margin" to y 900–1250.
4. Header: change the VO maximum as in §5.1.

Rejected from the brief: the 1995 setting, floating or legless passengers, and the lake bus with blood in the fuel tank. None of them is in the VO. The VO names no year, so a 1995 look is possible later, but it means re-dressing the bus and every costume, which is a far bigger patch than a colour swap.

### 5.4 EP-39 · इस्लामाबाद एयरपोर्ट का भूतिया रनवे · BHOOTIYA RUNWAY

Source: `STORY_39_Islamabad_Airport_ka_Bhootiya_Runway.md` in PR #42 (head `41f18df`), still pending your audits and approval. VO 594 characters, T = 50.00 s EST, END 51.83 s.

**Ghost (locked):** an adult ground worker, a tall gaunt man with ash-grey skin, sunken temples, deep black eye sockets and thin damp black hair. **Eyes: two glowing white pinpoints**; the file's pale yellow is changed because amber runway lights and the amber-lit window share every frame with him, and yellow pinpoints read as glints. A faded deep-red hand-knitted muffler wound twice over his nose and mouth, its loose end hanging dead straight. A **faded, grime-dulled yellow safety vest** with two dull silver bands that flare only when a light crosses them: a clean hi-vis vest would be the brightest shape in a 70%-black frame and would pull the eye off his face. Grey shalwar kameez, a dark brown sleeveless woollen sweater, black rubber boots caked with dry grey mud, long grey fingers with cracked black nails. His wrist folds backward past a natural angle on the down-stroke. No shadow. Only one ghost. No blood.

**Humans:** Captain Faraz (about 45, four gold stripes, a lanyard with two cards: his pilot ID and his old ground-crew ID) and First Officer Sana (about 32, three stripes), plus the tower controller, whose face is hidden. There is no night guard.

**States:** S1 throughout (muffled; only the eyes show).

| t | Beat | Who, state | Camera | Edit | Sound |
|---|---|---|---|---|---|
| 0.00 | Hook: the ghost waves beside the amber runway light; within 0.60 s his wrist folds backward | S1, M5 | Wide two-shot from between the pilot seats | — | ROOMTONE_COCKPIT from frame 0; HARNESS_RATTLE 0.15–0.40; HIT_SOFT_A, low, on the wrist fold |
| 3.51 | Sana clamps Faraz's wrist (3.55) | | Tight over-the-shoulder behind Faraz; the ghost framed between their hands and the pillar | In-clip cut | FABRIC_THUMP 3.55–3.70 |
| 6.00 | The airport at midnight: tower, aircraft and light in one line | S1, small | High-angle establishing shot, slow tilt | HARD CUT | WINDSOCK_FLAP 6.30–8.80 |
| 9.08 | The nose wheel behind the holding lines | | Low angle on the grass | In-clip cut | Silence |
| 11.32 | FIXED COMPARISON FRAMING: he waves; the muffler hangs straight while the windsock whips (tell) | S1 | Faraz's POV through the left windshield; runway light at x 120–260, y 1000–1180 | HARD CUT | Silence; PTT_CLICK 15.07 |
| 14.90 | Sana reports to the tower | | Over the shoulder behind Sana | In-clip cut | |
| 16.73 | The tower says the runway is empty | | Three-quarter two-shot | HARD CUT | PTT_CLICK 16.93 |
| 19.06 | Two cards on one lanyard: the old ground-crew ID | | Extreme close-up on the chest | In-clip cut | CARDS_CLACK 19.43–19.63 |
| 22.22 | Faraz's wet eye, an amber point trembling in his pupil | | Eye close-up | Dissolve 0.30 s (file) | SEAT_CREAK 24.52–24.82 |
| 25.21 | A fog bank thins the ghost to an outline | S1, faint | Fixed comparison framing | In-clip cut | |
| 27.89 | Faraz waves back; Sana recoils at 28.39 | | Medium two-shot from behind the right seat | HARD CUT at 27.79 | SLEEVE_RUSTLE 27.89–28.14; SEAT_THUMP 28.39–28.54 |
| 29.79 | The ghost's arm stops dead and drops | S1 | Long-lens close-up of the ghost | In-clip cut at 29.71 | Beds drain |
| 31.19 | MID SHOCK: the pinpoints slide down from above the cockpit and lock on the lens; a slight head tilt | S1, M3 + M2 | Close-up, eyes at y 700–900, very slow push-in | — | HIT_MID_A on the lock |
| 33.81 | Breath vapor; frost creeps in (33.91–35.31) | | Tight face close-up on Faraz | HARD CUT at 33.61 | FROST_CRACKLE |
| 35.61 | PROXIMITY: the spot beside the light is empty; he stands halfway, three times larger | S1, M6 | Fixed comparison framing | In-clip cut | HIT_SOFT_C, then silence until the knock |
| 39.44 | He is suddenly right outside the glass | S1 | Extreme close-up at the windshield past Faraz's shoulder | HARD CUT | Silence |
| 40.44 | PEAK: one hard knuckle knock ("खट!") and a burst of frost | S1 | Same | — | KNUCKLE_KNOCK_GLASS + HIT_MID_B |
| 40.77 | The tower: someone on the plane is waving at us | | Over the shoulder behind the controller | In-clip cut | BINOCULARS_CLACK 41.54 |
| 44.76 | He stands on the nose, waving at the tower | S1 | Faraz's POV | HARD CUT | BOOTS_SCRAPE_METAL 44.91–45.21 |
| 47.34 | Exterior: the cockpit window glows like a street lamp; he leans on it | S1 | Exterior medium-wide at cockpit height | In-clip cut | DRAIN |
| 50.00–51.20 | HOLD: he stops waving and stands utterly still | | Holds | | The cockpit hum falls away; room tone at −55 dBFS |
| 51.20 | FINAL: his head turns from the tower to the lens; the pinpoints lock | S1, M3 | Same exterior, pushed in so his eyes sit at y 600–900 | F-FINAL | STING_FINAL_A |
| 51.70–51.83 | 3 f black, then the loop | | | | |

**Patches to `STORY_39` in PR #42 (not applied yet):**

1. Eyes: change "small pale yellow pinpoint eyes" to "small glowing white pinpoint eyes" everywhere.
2. Vest: change "a fluorescent yellow reflective safety vest with two silver reflective bands" to "a faded, grime-dulled yellow safety vest whose two dull silver bands flare only when a light crosses them".
3. Fixed comparison framing (IMG-05, 10, 14 and 17, and their VIDs): put the runway light at x 120–260, y 1000–1180. Today it sits in the lower-left corner of the windshield, which lands in the bottom UI band.
4. VID-09: add a tail beat. *From 5.24s to 6.99s: he stops waving and holds utterly still, one hand on the window frame; at 6.44s his head turns from the tower to the lens and his pinpoints lock; hold to 6.99s.* Net length goes from 5.24 s to 6.99 s.
5. Add the Ghost Exception to all nine VIDs.
6. Header: change the VO maximum as in §5.1.

Rejected from the brief: a burned ghost plane, hanging burned skeletons, a night guard. None of them is in the VO. If you ever make that version, keep the aircraft fictional and unmarked, because Islamabad has two real crash histories (Airblue 202 in 2010, Bhoja Air 213 in 2012).

---

## Appendix A — Measurement method

- **Trailer copies:** Dailymotion `x6lszmk` (*The Nun* teaser, 92.9 s), `x8mblp4` (*The Nun II* official trailer, 132.0 s) and `x9o8l5s` (*The Conjuring: Last Rites* official trailer, 145.6 s). Their runtimes match the Warner Bros. YouTube uploads `pzD9zGcUNrw`, `QF-oyCwaArU` and `bMgfsdYoEEo`, which refused the sandbox.
- **Picture:** ffmpeg 9.0.2; every frame decoded at the native 23.976 fps, scaled to 256 px wide greyscale, letterbox rows removed. Deep shadow = luma below 40 (8-bit video range, about 11% above black). Near-black = below 25. Cuts come from gamma-lifted frame differences plus a 32-bin histogram distance; dissolves are undercounted, so the teaser's 18 shots is a floor. Flashes = shots of 3 frames or fewer that are at least 25 luma levels brighter than both neighbours. Key moments were checked by eye on frame-by-frame contact sheets.
- **Audio:** mono at 44.1 kHz; 30 ms RMS windows every 10 ms. Quiet gap = under −45 dBFS for at least 0.25 s. Hit = a rise of at least 20 dB within 80 ms to at least −14 dBFS. Loudness from ffmpeg `ebur128` (integrated, LRA, sample peak).
- **Caveats:** these are web re-encodes with 128 kbps AAC audio. Peaks above 0 dBFS are codec overshoot, and levels may differ from the masters by about ±0.5 dB. Hit levels are 30 ms RMS, not true peak.

## Appendix B — Sources

- [Google Vids: generate video clips](https://support.google.com/docs/answer/16143507): 24 fps, 720p or 1080p, 16:9 or 9:16, 3–15 s per clip, up to 7 Ingredient images.
- YouTube Shorts safe area from Google's vertical-video overlay, as measured by [short.now](https://short.now/tools/youtube-shorts-safe-zone/) and [socialync](https://www.socialync.io/tools/safe-zones/youtube-shorts).
- Meta Reels margins of 14% / 35% / 6%: [adsuploader](https://adsuploader.com/blog/meta-ads-safe-zones); the lower-right block: [camclo3d](https://camclo3d.com/tools/instagram-reels-safe-zone).
- Flash limits: [Ofcom guidance](https://www.ofcom.org.uk/siteassets/resources/documents/tv-radio-and-on-demand/broadcast-guidance/gn_flash.pdf), [WCAG 2.3](https://www.w3.org/WAI/WCAG21/Understanding/three-flashes.html), [PEAT](https://trace.umd.edu/peat/).
- SFX licences: [Pixabay FAQ](https://pixabay.com/service/faq/), [Sonniss GDC licence](https://sonniss.com/gdc-bundle-license/), [BBC Sound Effects licensing](https://sound-effects.bbcrewind.co.uk/licensing).
- YouTube loudness normalisation to about −14 LUFS, turn-down only: [stream-q](https://stream-q.com/en/guides/loudness-for-streaming-platforms). YouTube does not publish an official figure.

Source content was paraphrased for compliance with licensing restrictions.
