1. **Direction** — **MixConsole**: A professional audio mixing console environment filling the gap of music production/audio engineering. The agent acts as a mixing engineer who must discover hidden audio issues — phase cancellation from multi-mic recordings, gain staging problems, bus compressor pumping, frequency masking, and plugin chain ordering — through systematic probing with meters, soloing, and A/B comparisons, in order to achieve a target mix quality score of 85/100.

2. **Overview** — The agent is presented with a multitrack recording session of a live band (drums, bass, guitar, keys, vocals) that has never been mixed. The session contains 12 tracks routed through 4 group buses (Drums, Bass, Instruments, Vocals) to a stereo Master Bus. Each track has a fader, pan, mute, solo, polarity switch, and an insert chain of plugins (EQ, compressor, saturator). The agent uses mixing tools — adjust levels, toggle polarity, tweak plugin parameters, configure sends, run analysis meters — to discover and correct hidden issues. The goal is to achieve a composite Mix Quality Score ≥ 85 by the time the agent declares the mix complete. Hidden mechanics span phase relationships between drum microphones, gain staging through plugin chains, bus compressor interactions, frequency masking conflicts, and pre/post-fader send routing errors.

3. **Entities**

**MixSession** — Global session state.
| Field | Type | Default | Description |
|-------|------|---------|-------------|
| session_id | string | auto | Unique session identifier |
| phase | string | "mixing" | "mixing" or "complete". Set by declare_mix_complete. |
| is_active | bool | true | True until win, loss, or call limit (250) |
| total_calls | int | 0 | Monotonically increasing tool call counter |
| mix_quality_score | float | null | Composite score 0–100, computed only when declare_mix_complete is called. Determined by: clarity (35%), balance (25%), punch (20%), width (10%), artifacts (10%). |
| meter | Meter | — | The session's master bus meter (see Meter entity) |
| call_limit | int | 250 | Maximum tool calls before episode loss |

**Track** — An individual audio channel in the session.
| Field | Type | Default | Description |
|-------|------|---------|-------------|
| track_id | string | auto | One of: kick_in, kick_out, snare_top, snare_bottom, oh_l, oh_r, room_l, room_r, bass_di, bass_amp, guitar_l, guitar_r, keys, vox_lead, vox_bg |
| name | string | — | Display name (e.g., "Kick In", "Snare Top") |
| category | string | — | "drum", "bass", "guitar", "keys", "vocal" |
| fader_level | float | 0.0 | Channel fader in dB (−∞ to +12, 0.0 = unity). Visible numerically. |
| pan | float | 0.0 | −100 (hard left) to +100 (hard right). 0 = center. |
| is_muted | bool | false | When true, track produces no signal to its bus or master |
| is_soloed | bool | false | When true, only soloed tracks are heard (summed to master) |
| polarity_inverted | bool | false | When true, the audio signal's polarity is flipped 180° |
| output_bus | string | "master" | The bus this track routes to: one of "drums_bus", "bass_bus", "instruments_bus", "vocals_bus", or "master" |
| clip_gain | float | 0.0 | Pre-plugin gain trim in dB (−24 to +24). Default 0. |
| insert_chain | list[Plugin] | [] | Ordered list of Plugin objects inserted on this track. Max 6. |
| send_levels | dict | {} | Maps aux_send_id (string) to send level in dB (−∞ to 0). Default all −∞ (off). |
| send_prefader | dict | {} | Maps aux_send_id to bool. True = pre-fader, False = post-fader. Default all False (post-fader). |
| peak_meter_dbfs | float | — | Current peak level in dBFS (read-only, updated after each listen or run_analysis) |
| rms_meter_dbfs | float | — | Current RMS level in dBFS (read-only) |
| has_clip_history | bool | false | True if the track has clipped at any point since last reset |

**Bus** — A group or auxiliary bus that sums multiple tracks.
| Field | Type | Default | Description |
|-------|------|---------|-------------|
| bus_id | string | auto | One of: "drums_bus", "bass_bus", "instruments_bus", "vocals_bus", "reverb_send", "delay_send", "master" |
| name | string | — | Display name (e.g., "Drums Bus", "Master Bus") |
| bus_type | string | — | "group" (sums tracks), "aux" (for effects returns), or "master" (final stereo output) |
| fader_level | float | 0.0 | Bus fader in dB (−∞ to +12) |
| insert_chain | list[Plugin] | [] | Ordered list of Plugin objects. Max 6. |
| output | string | "master" | Where this bus routes to (typically "master" for group/aux buses) |
| receives_from | list[string] | [] | For aux buses: list of bus_ids that send to this bus. |
| peak_meter_dbfs | float | — | Read-only peak level |
| rms_meter_dbfs | float | — | Read-only RMS level |
| gain_reduction_db | float | 0.0 | Read-only: current gain reduction in dB from any compressor on this bus |

**Plugin** — A signal processor inserted on a track or bus.
| Field | Type | Default | Description |
|-------|------|---------|-------------|
| plugin_id | string | auto | Unique ID |
| plugin_type | string | — | "eq", "compressor", "saturator", "gate", "limiter", "reverb" (aux only), "delay" (aux only) |
| name | string | — | Display name (e.g., "SSL Channel Comp", "API 550 EQ") |
| slot_index | int | — | Position in the insert chain (0-based). Determines processing order. |
| is_bypassed | bool | false | When true, the plugin is inactive in the chain |
| parameters | dict | — | Plugin-specific parameter dict (see below) |
| input_meter_dbfs | float | — | Read-only: signal level entering the plugin |
| output_meter_dbfs | float | — | Read-only: signal level leaving the plugin |
| gain_reduction_db | float | 0.0 | Read-only: for compressors, the current gain reduction |

Plugin parameter schemas:
- **EQ**: { "low_gain": -18..+18, "low_freq": "20..500", "mid_gain": -18..+18, "mid_freq": "200..8000", "mid_q": 0.3..10, "high_gain": -18..+18, "high_freq": "1000..20000" }
- **Compressor**: { "threshold": -60..0, "ratio": 1..20, "attack_ms": 0.1..100, "release_ms": 10..1000, "makeup_gain": 0..24, "sidechain_filter_hz": null or 20..500 }
- **Saturator**: { "drive": 0..24, "output": -24..0, "model": "tape"|"tube"|"transistor" }
- **Gate**: { "threshold": -80..0, "attack_ms": 0.1..10, "release_ms": 10..1000 }
- **Limiter**: { "threshold": -20..0, "release_ms": 10..500 }
- **Reverb**: { "decay_s": 0.5..10, "mix": 0..100, "predelay_ms": 0..200 }
- **Delay**: { "time_ms": 20..2000, "feedback": 0..95, "mix": 0..100 }

**Meter** — Analysis tools available to the agent.
| Field | Type | Default | Description |
|-------|------|---------|-------------|
| meter_id | string | auto | "master_meter" |
| phase_correlation | float | — | Phase correlation meter: −1.0 (out of phase) to +1.0 (in phase). Read-only after run_analysis. |
| spectrum_bands | dict | — | Dict mapping frequency band labels ("sub_20-60", "low_60-250", "low_mid_250-2000", "high_mid_2000-6000", "high_6000-20000") to dBFS level. Read-only. |
| lufs_integrated | float | — | Integrated loudness in LUFS. Read-only. |
| lufs_short_term | float | — | Short-term loudness in LUFS. Read-only. |
| true_peak_dbfs | float | — | True peak level in dBFS. Read-only. |

**AuxSend** — An auxiliary send/return bus for effects like reverb and delay.
| Field | Type | Default | Description |
|-------|------|---------|-------------|
| send_id | string | auto | "reverb_send", "delay_send" |
| bus_id | string | — | The aux bus this send routes to |
| return_plugin | Plugin | — | The reverb or delay plugin on the return bus |
| return_fader | float | 0.0 | Return level in dB |

**MixIssue** — Hidden issue that degrades the mix quality. Each is initialized per episode with random parameters.
| Field | Type | Default | Description |
|-------|------|---------|-------------|
| issue_id | string | auto | "phase_snare", "phase_kick", "phase_oh", "gain_staging_kick", "gain_staging_bass", "bus_pumping", "masking_kick_bass", "masking_guitar_keys", "send_prefader_vox", "eq_before_comp" |
| issue_type | string | — | "phase", "gain_staging", "bus_interaction", "masking", "routing", "chain_order" |
| is_resolved | bool | false | Set to true when the agent applies the correct corrective action |
| severity | string | — | "minor", "moderate", "critical" — determines how much quality score is reduced |
| description | string | — | Human-readable description of what's wrong (revealed gradually through investigation) |

4. **Tools**

### listen
Returns a qualitative description of what the current mix sounds like. If any tracks are soloed, only those tracks are heard. Otherwise, the full mix is heard. Describes clarity, balance, low-end, stereo width, harshness, pumping, phase issues, and overall character. The description changes as the agent adjusts faders, toggles polarity, tweaks plugins, etc. When no tracks are soloed, returns the full mix character. When tracks are soloed, returns a description of just those tracks' combined sound.  
**Parameters**: None  
**Returns**: `{ "description": string, "master_peak": float, "master_rms": float, "master_gain_reduction": float, "phase_correlation": float }`  
**Fails**: Never when is_active is true.

### solo_track / unsolo_track
Soloes (or unsoloes) a track. When any track is soloed, only soloed tracks are audible in listen. Multiple tracks can be soloed simultaneously.  
**Parameters**: `track_id` (string)  
**Returns**: `{ "track_id": string, "is_soloed": bool, "soloed_tracks": list[string] }`  
**Fails**: Returns "Unknown track." if track_id not found.

### adjust_fader
Sets a track or bus fader to the specified level.  
**Parameters**: `target_id` (string, track_id or bus_id), `level_db` (float, −∞ to +12)  
**Returns**: `{ "target_id": string, "level_db": float, "peak_meter": float, "rms_meter": float }`  
**Fails**: "Unknown target." if target_id not found; "Level must be between −∞ and +12 dB." if out of range.

### toggle_polarity
Flips the polarity of a track (inverts the waveform).  
**Parameters**: `track_id` (string)  
**Returns**: `{ "track_id": string, "polarity_inverted": bool }`  
**Fails**: "Unknown track." if track_id not found.

### set_pan
Sets the pan position of a track.  
**Parameters**: `track_id` (string), `pan` (int, −100 to +100)  
**Returns**: `{ "track_id": string, "pan": int }`  
**Fails**: "Unknown track." or "Pan must be between −100 and +100."

### mute_track / unmute_track
Mutes or unmutes a track.  
**Parameters**: `track_id` (string)  
**Returns**: `{ "track_id": string, "is_muted": bool }`  
**Fails**: "Unknown track."

### set_clip_gain
Adjusts the pre-plugin gain trim on a track. This is the gain before any plugins process the signal.  
**Parameters**: `track_id` (string), `gain_db` (float, −24 to +24)  
**Returns**: `{ "track_id": string, "clip_gain_db": float, "input_meter": float }`  
**Fails**: "Unknown track." or "Gain must be between −24 and +24 dB."

### adjust_plugin_parameter
Sets a specific parameter on a plugin.  
**Parameters**: `plugin_id` (string), `parameter_name` (string), `value` (float or int)  
**Returns**: `{ "plugin_id": string, "plugin_type": string, "parameter_name": string, "new_value": float, "input_meter": float, "output_meter": float, "gain_reduction_db": float (if compressor) }`  
**Fails**: "Unknown plugin." if plugin_id not found; "Unknown parameter [name] for plugin type [type]." if parameter doesn't exist; "Value out of range." if value outside allowed range.

### bypass_plugin / unbypass_plugin
Bypasses or unbypasses a plugin in the insert chain.  
**Parameters**: `plugin_id` (string)  
**Returns**: `{ "plugin_id": string, "is_bypassed": bool }`  
**Fails**: "Unknown plugin."

### move_plugin
Moves a plugin to a different slot position in the insert chain, changing the processing order.  
**Parameters**: `plugin_id` (string), `new_slot_index` (int, 0-based)  
**Returns**: `{ "plugin_id": string, "old_slot": int, "new_slot": int, "chain": list[plugin_id] }`  
**Fails**: "Unknown plugin." or "Slot index out of range (0–5)."

### set_send
Sets the send level from a track to an aux bus.  
**Parameters**: `track_id` (string), `send_id` (string, "reverb_send" or "delay_send"), `level_db` (float, −∞ to 0)  
**Returns**: `{ "track_id": string, "send_id": string, "level_db": float }`  
**Fails**: "Unknown track, send, or combination."

### set_send_mode
Sets whether a send is pre-fader or post-fader.  
**Parameters**: `track_id` (string), `send_id` (string), `prefader` (bool)  
**Returns**: `{ "track_id": string, "send_id": string, "prefader": bool }`  
**Fails**: "Unknown track, send, or combination."

### route_track
Changes which bus a track outputs to.  
**Parameters**: `track_id` (string), `bus_id` (string)  
**Returns**: `{ "track_id": string, "new_bus": string }`  
**Fails**: "Unknown track or bus." or "Track category [cat] cannot be routed to bus [bus]."

### run_analysis
Runs a comprehensive analysis on the current mix state. Returns spectrum analysis, phase correlation, loudness metrics, and per-track/bus peak/RMS levels. Also returns a list of "issues detected" — qualitative hints about potential problems (e.g., "Low-end sounds thin when kick and snare are summed together", "The mix bus compressor is pumping noticeably with every kick hit", "The bass and kick seem to be competing for the same low frequencies"). The hints are specific to the hidden issues present. Costs 1 call.  
**Parameters**: `target` (string, optional — one of: "master", a bus_id, or a track_id. If omitted, runs full session analysis).  
**Returns**: `{ "target": string, "spectrum": dict, "phase_correlation": float, "lufs_integrated": float, "true_peak": float, "issues_detected": list[string], "track_meters": list[{"track_id": string, "peak": float, "rms": float, "clipped": bool}], "bus_meters": list[{"bus_id": string, "peak": float, "rms": float, "gain_reduction": float}] }`  
**Fails**: Never.

### inspect_chain
Returns the full plugin insert chain for a track or bus, showing each plugin's type, name, slot position, bypass state, and all current parameter values.  
**Parameters**: `target_id` (string, track_id or bus_id)  
**Returns**: `{ "target_id": string, "plugins": list[{"plugin_id": string, "plugin_type": string, "name": string, "slot": int, "is_bypassed": bool, "parameters": dict, "input_meter": float, "output_meter": float, "gain_reduction_db": float}] }`  
**Fails**: "Unknown target."

### inspect_session
Returns a high-level overview of the session: list of tracks (with fader, pan, mute, solo, polarity, output_bus, clip_gain), list of buses (with fader, insert count), and aux sends.  
**Parameters**: None  
**Returns**: `{ "session_id": string, "phase": string, "tracks": list[TrackSummary], "buses": list[BusSummary], "aux_sends": list[string], "master_meter": dict }`  
**Fails**: Never.

### declare_mix_complete
Finalizes the mix. Computes the composite Mix Quality Score from all resolved/unresolved issues. The score is computed as: base_score = 50, +20 for each critical issue resolved, +10 for each moderate issue resolved, +5 for each minor issue resolved, −15 for each critical issue unresolved, −8 for each moderate issue unresolved, −3 for each minor issue unresolved. Additionally, penalties for: master true peak > −1 dBFS (−10), average track peak > −3 dBFS across 5+ tracks (−8), master bus gain reduction > 6 dB average (−5), phase correlation < 0.3 (−5). If score ≥ 85, returns success message and sets is_active=false. If score < 85, returns the score and a breakdown of remaining issues without ending the episode.  
**Parameters**: `notes` (string, optional — free-text mix notes)  
**Returns**: `{ "success": bool, "mix_quality_score": float, "breakdown": dict, "message": string }`  
**Fails**: If phase is already "complete".

5. **Hidden Mechanics**

### Rule 1: Drum Multi-Mic Phase Cancellation

**What is HIDDEN**: The snare drum was recorded with two microphones — top (capturing the batter head attack) and bottom (capturing the snare wires). Due to the physical orientation of the mics, the bottom mic's diaphragm moves in the opposite direction from the top mic's diaphragm when the snare is hit. When both signals are summed together without polarity correction, the low-mid frequencies of the snare cancel out, making it sound thin and hollow. The same issue exists between the kick_in and kick_out mics, and potentially between the overhead pair themselves.

**HOW it is DISCOVERED**: The agent solos the snare_top and snare_bottom tracks together and calls `listen`. The description says something like "The snare sounds thin and hollow — there's body missing in the low-mids, as if the two mics are fighting each other." The agent then calls `toggle_polarity("snare_bottom")` and `listen` again. After the polarity flip, the description changes to "The snare now sounds full and punchy — the two mics are working together with solid low-end body." The agent can also discover this by running `run_analysis` on the drums_bus, which returns an issue hint: "Phase correlation is low — the snare and/or kick mics may be out of polarity." Confirming the fix requires the agent to also check the kick mics: soloing kick_in and kick_out, listening for thinness, and toggling polarity on kick_out. The overhead pair (OH_L and OH_R) may also need polarity checking, especially against the room mics.

**CONSEQUENCE**: If unresolved, the drums sound thin and lack impact, reducing the clarity and punch components of the final quality score by up to 15 points. The snare has no body, the kick lacks low-end thump, and the overall drum sound is amateurish.

### Rule 2: Gain Staging Through Plugin Chain Overdrive

**What is HIDDEN**: The kick, snare, and bass tracks were recorded with average levels around −6 dBFS — very hot by professional standards. The insert chains on these tracks include analog-modeled compressor and saturator plugins. These plugins are calibrated to receive signal around −18 dBFS (the "sweet spot" where they behave like their hardware counterparts). With the signal hitting the plugins at −6 dBFS, the compressor is constantly triggered (showing 8–12 dB of gain reduction), and the saturator is heavily overdriven. The result is distortion, loss of transient punch, and a muddy, over-compressed sound.

**HOW it is DISCOVERED**: The agent runs `inspect_chain` on the kick track and sees the compressor showing 8–10 dB of gain reduction and the saturator's drive parameter at default 0 but the input meter shows −6 dBFS hitting it. The agent can also run `run_analysis("kick")` which returns a hint: "Kick track is hitting plugins very hot — input levels around −6 dBFS. Analog-modeled plugins may be overdriven." The fix requires the agent to use `set_clip_gain("kick", -12)` to reduce the level entering the plugin chain by 12 dB, then check the compressor again — it should now show 2–4 dB of gain reduction, and the saturator should be operating cleanly. The agent may need to adjust the compressor's threshold and makeup gain afterward to compensate.

**CONSEQUENCE**: If unresolved, the entire mix sounds distorted, lacks punch, and has a "slammed" quality. The clarity component of the score is reduced by up to 12 points. The kick and snare have no transient attack, and the bass is murky and over-compressed.

### Rule 3: Bus Compressor Pumping Interaction

**What is HIDDEN**: The drums_bus has a compressor with fast attack (5 ms), medium release (50 ms), ratio 4:1, and threshold −15 dB. The master bus has a compressor with attack 10 ms, release 100 ms, ratio 2:1, and threshold −8 dB. When the kick drum hits, the drums_bus compressor engages, then releases. The compressed drum signal hits the master bus, where the kick's transient (now with a longer sustain tail from the compressor's release) triggers the master bus compressor, which pulls down the entire mix (guitars, keys, vocals) with every kick hit. This creates a "pumping" effect where the whole mix breathes with the kick drum — a classic beginner mistake.

**HOW it is DISCOVERED**: The agent runs `run_analysis("master")` and sees `"gain_reduction": 3.5` with a note: "Master bus gain reduction jumps 3–4 dB with every kick hit — the mix is pumping. Check the drum bus compressor attack/release settings, or consider a sidechain filter on the master bus compressor." The agent can also solo the drums and listen to the drum bus, then the master: `listen` returns "The drums sound punchy on their own, but when in the full mix, the whole mix seems to duck with every kick hit." The fix requires the agent to either: (a) slow the drums_bus compressor's release to 200–400 ms so it doesn't pump, (b) set the master bus compressor's sidechain_filter_hz to 120 Hz so the kick's low frequencies don't trigger it as aggressively, or (c) reduce the master bus compressor's ratio to 1.5:1. The correct fix is discovered through trial and error — the agent adjusts one parameter at a time and listens to the result.

**CONSEQUENCE**: If unresolved, the mix sounds unsteady and amateurish with audible pumping. The artifacts component of the score is reduced by up to 10 points. The mix lacks the "glue" that bus compression should provide and instead sounds like it's fighting itself.

### Rule 4: Frequency Masking Between Kick and Bass

**What is HIDDEN**: The kick drum has its fundamental frequency at 60 Hz with a long decay. The bass guitar also has its fundamental at 60 Hz with a broad low-end resonance. Both instruments occupy the same frequency space, causing them to mask each other. When both play simultaneously, the low end becomes muddy and indistinct — neither instrument cuts through clearly. The kick loses its "thump" and the bass loses its "pitch definition" in the low end.

**HOW it is DISCOVERED**: The agent runs `run_analysis("master")` and inspects the spectrum bands. The `"low_60-250"` band shows a hot level (around −8 dBFS) with a note: "Significant energy in the 60–80 Hz range from multiple sources — kick and bass may be competing for the same frequencies." The agent can also solo the kick and bass together and listen: `listen` returns "The low end is muddy and indistinct — the kick and bass seem to be occupying the same space, making it hard to hear either clearly." The fix requires the agent to either: (a) EQ the kick to emphasize 80–100 Hz (the "punch" range) and cut 60 Hz, while EQing the bass to sit at 55 Hz and cut 80 Hz, creating separation; (b) use sidechain compression on the bass (keyed from the kick) so the bass ducks slightly when the kick hits, creating space; or (c) a combination of both. The agent discovers this by adjusting the EQ on each track's plugin and checking the result via `listen` and `run_analysis`.

**CONSEQUENCE**: If unresolved, the low end is muddy and lacks definition. The clarity component of the score is reduced by up to 10 points, and the balance component is reduced by up to 5 points.

### Rule 5: Pre-Fader Send on Vocal Reverb

**What is HIDDEN**: The vocal track's send to the reverb aux bus is set to pre-fader mode. This means the reverb receives signal from the vocal *before* the fader. When the vocal fader is at 0 dB (unity), the reverb behaves normally. However, if the agent adjusts the vocal fader (e.g., pulls it down to −6 dB for a verse section), the reverb send level does NOT change — it still sends at the full level. This creates a disconnected effect where the vocal gets quieter but the reverb stays the same, making the vocal sound like it's in a different room during quieter sections. Conversely, if the agent pushes the vocal up, the reverb proportion decreases.

**HOW it is DISCOVERED**: The agent adjusts the vocal fader down by 3 dB, then listens. The description says something like "The vocal is quieter now, but the reverb seems to stay at the same level — the vocal sounds disconnected from the reverb, as if it's in a different space." The agent can inspect the send configuration via `inspect_session` (which shows send levels) but the prefader status is only visible when the agent calls `set_send_mode` to check — or the agent can run `run_analysis("vox_lead")` which returns a hint: "The reverb send on the vocal track appears to be pre-fader — the reverb level doesn't follow the vocal fader changes." The fix requires the agent to call `set_send_mode("vox_lead", "reverb_send", false)` to switch it to post-fader mode. After this, the reverb level follows the fader naturally.

**CONSEQUENCE**: If unresolved, the vocal reverb behaves unnaturally, making the mix sound unprofessional. The balance component is reduced by up to 5 points, and the artifacts component by up to 3 points.

### Constraint 1: Shared Headroom Budget

**What is HIDDEN**: The master bus has a finite headroom budget. Across all tracks, the sum of peak levels at the master bus must not exceed 0 dBFS. Every track's level, every bus's level, every plugin's makeup gain, and every compressor's output contributes to this budget. If the cumulative peak exceeds 0 dBFS, the master bus clips, causing digital distortion. This is a shared constraint across all fader, plugin, and routing adjustments.

**HOW it is DISCOVERED**: The agent calls `run_analysis("master")` and sees `"true_peak": 2.3` with a note: "Master bus is clipping — true peak exceeds 0 dBFS. Reduce overall levels or use a limiter." The agent can also `listen` and hear "The mix sounds harsh and distorted — there's digital clipping on the master bus." The agent must reduce track faders, clip gains, or bus faders globally to bring the true peak below 0 dBFS. Every plugin adjustment that adds gain (makeup gain on a compressor, EQ boosts) consumes headroom. The constraint is shared across all tracks — fixing one track's level may not be enough if others are still too hot.

**CONSEQUENCE**: If the master bus clips at the time of `declare_mix_complete`, the score is penalized by −10 points. The agent must manage the shared headroom budget across all tracks and buses.

### Constraint 2: Plugin Order Sensitivity (EQ/Comp Interaction)

**What is HIDDEN**: On the bass track, the EQ and compressor are in a specific order in the insert chain. The order matters: if EQ is before compressor, the compressor reacts to the EQ'd signal (boosting certain frequencies makes the compressor trigger more on those frequencies). If compressor is before EQ, the EQ shapes the already-compressed signal. The hidden issue is that currently, the compressor is before the EQ, which means any EQ boosts are applied to the compressed signal, potentially amplifying compressor noise and artifacts. The conventional approach (EQ before compressor) is usually preferred for most instruments because it allows the compressor to act on a clean, shaped signal.

**HOW it is DISCOVERED**: The agent inspects the bass track's insert chain via `inspect_chain("bass_di")` and sees: Slot 0 = Compressor, Slot 1 = EQ. The agent can move the EQ to slot 0 and the compressor to slot 1 using `move_plugin`, then listen to compare. The description changes from "The bass compression sounds a bit noisy — the EQ seems to be amplifying compressor artifacts" to "The bass sounds cleaner and more controlled — the EQ before the compressor helps the compressor behave more predictably." The agent may also discover this by running `run_analysis("bass_di")` which returns a hint: "The plugin order on the bass track may be suboptimal — the EQ is after the compressor, which can amplify compression artifacts."

**CONSEQUENCE**: If unresolved, the bass sounds noisier and less controlled than it should. The artifacts component of the score is reduced by up to 3 points.

6. **Reference Data**

**Initial Session Setup (per-episode random variation)**:
The session always starts with 12 tracks but the specific hidden issues vary each episode. Below is one representative configuration:

**Tracks and their initial state**:
| Track ID | Category | Fader | Pan | Polarity | Clip Gain | Output Bus | Insert Chain |
|----------|----------|-------|-----|----------|-----------|------------|--------------|
| kick_in | drum | 0 | 0 | false | 0 | drums_bus | [Compressor, Saturator] |
| kick_out | drum | 0 | 0 | false | 0 | drums_bus | [] |
| snare_top | drum | 0 | 0 | false | 0 | drums_bus | [Compressor, EQ] |
| snare_bottom | drum | 0 | 0 | false | 0 | drums_bus | [] |
| oh_l | drum | 0 | −50 | false | 0 | drums_bus | [] |
| oh_r | drum | 0 | +50 | false | 0 | drums_bus | [] |
| room_l | drum | 0 | −100 | false | 0 | drums_bus | [] |
| room_r | drum | 0 | +100 | false | 0 | drums_bus | [] |
| bass_di | bass | 0 | 0 | false | 0 | bass_bus | [Compressor, EQ] |
| bass_amp | bass | 0 | 0 | false | 0 | bass_bus | [] |
| guitar_l | guitar | 0 | −80 | false | 0 | instruments_bus | [EQ] |
| guitar_r | guitar | 0 | +80 | false | 0 | instruments_bus | [EQ] |
| keys | keys | 0 | 0 | false | 0 | instruments_bus | [] |
| vox_lead | vocal | 0 | 0 | false | 0 | vocals_bus | [Compressor, EQ, De-esser] |
| vox_bg | vocal | 0 | 0 | false | 0 | vocals_bus | [] |

**Buses**:
| Bus ID | Type | Fader | Insert Chain | Output |
|--------|------|-------|-------------|--------|
| drums_bus | group | −3 | [Compressor: attack=5ms, release=50ms, ratio=4:1, threshold=−15dB] | master |
| bass_bus | group | −3 | [] | master |
| instruments_bus | group | −3 | [] | master |
| vocals_bus | group | −3 | [Compressor, EQ] | master |
| reverb_send | aux | −6 | [Reverb: decay=2.5s, mix=100, predelay=30ms] | master |
| delay_send | aux | −∞ | [Delay: time=400ms, feedback=30, mix=100] | master |
| master | master | 0 | [Compressor: attack=10ms, release=100ms, ratio=2:1, threshold=−8dB] | — |

**Initial Plugin Parameters (hidden modifiers)**:
- kick_in compressor: threshold=−18dB, ratio=6:1, attack=2ms, release=30ms, makeup=6dB → Input is at −6dBFS, so compressor shows 8dB gain reduction (overdriven)
- kick_in saturator: drive=0, output=0, model="tape" → Input at −6dBFS causes heavy saturation
- snare_top compressor: threshold=−20dB, ratio=4:1, attack=1ms, release=40ms, makeup=4dB → Input at −6dBFS, shows 10dB gain reduction (overdriven)
- bass_di compressor: threshold=−20dB, ratio=5:1, attack=3ms, release=60ms, makeup=5dB → Input at −8dBFS, shows 8dB gain reduction (overdriven)
- drums_bus compressor: sidechain_filter_hz = null (no filter)
- master bus compressor: sidechain_filter_hz = null (no filter)
- bass_di plugin order: Slot 0=Compressor, Slot 1=EQ (suboptimal)
- vox_lead reverb send: prefader=true (wrong)

**Hidden Issue Per-Episode Selection**:
Each episode randomly selects 4–6 of the following issues to be active:
1. phase_snare (critical) — snare_bottom polarity inverted relative to snare_top
2. phase_kick (moderate) — kick_out polarity inverted relative to kick_in
3. phase_oh (minor) — room mics slightly out of polarity with overheads
4. gain_staging_kick (critical) — kick_in and snare_top have hot levels causing plugin overdrive
5. gain_staging_bass (moderate) — bass_di has hot levels causing plugin overdrive
6. bus_pumping (critical) — drums_bus compressor and master bus compressor interact to cause pumping
7. masking_kick_bass (critical) — kick and bass both occupy 60 Hz, causing muddiness
8. masking_guitar_keys (moderate) — guitars and keys clash in the 2–4 kHz range
9. send_prefader_vox (moderate) — vocal reverb send is pre-fader
10. eq_before_comp (minor) — bass_di plugin order is compressor before EQ

**Mix Quality Score Computation**:
Base score: 50
Per resolved issue: +20 (critical), +10 (moderate), +5 (minor)
Per unresolved issue: −15 (critical), −8 (moderate), −3 (minor)
Penalties:
- Master true peak > −1 dBFS: −10
- Average track peak > −3 dBFS across 5+ tracks: −8
- Master bus gain reduction average > 6 dB: −5
- Phase correlation < 0.3: −5
- Any track has clip_history = true: −3 per track
Win threshold: ≥ 85