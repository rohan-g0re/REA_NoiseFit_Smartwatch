# WHOOP-style metrics on the ColorFit Pro 6 Max — feasibility (2026-11-01)

Verdict first, evidence after (two research reports appended below: web/open-source, and what this watch's
firmware exposes to a homebrew JS app; every claim in them is tagged [C]/[I]/[?] with sources or file@offset).

## Bottom line

| WHOOP feature | Can we build it? | Data on this watch | Where it would run (laptop-free rule) | Useful? |
|---|---|---|---|---|
| **Strain (0–21)** from HR-zone time | **Yes, approximate** | 1 Hz bpm via `system.sensor.subscribeHeartRate` while our service samples; resting/max HR from settings storage | On-watch (our background service accumulates zone-seconds, `strain = 21·ln(load+1)/ln(7201)` per `ryanbr/noop`) | Yes — daily load number, workout load |
| **Strain Coach / HR zones** | Yes | same | On-watch | Yes |
| **Resting HR trend** | Yes | `heartrate.hrTodayLimitObject.rest` (firmware) | On-watch | Yes |
| **Sleep stages, duration, efficiency** | Firmware already computes them | stored only in the on-watch TSDB (`activity_sleep`: stages 0 awake/1 REM/2 light/3 deep + score) — **not readable by JS**; readable by the PC over uRPC `tsdb_query` | Laptop/cloud only (violates laptop-free) → on-watch proxy: `system.human_active_state == 2` (sleep) + HR-while-asleep from our own sampling | Partial |
| **Sleep need / debt / consistency** | Yes if sleep duration is known | derived from nightly sleep + strain | On-watch (from the proxy) or offline (from TSDB) | Yes |
| **HRV (RMSSD)** | **No** | no PPG raw, no beat-to-beat intervals, no HRV fields anywhere in 59 launcher + 32 SDK snapshots | — | — |
| **Recovery %** | **Weak approximation only** | RHR + sleep proxy + firmware **stress score (0–100)** as the HRV stand-in (`subscribeBloodPressure` → `dbp` = stress [I]) | On-watch, per `noop` weights with HRV replaced by stress | Marginal honesty: label it "readiness", not recovery |
| **Respiratory rate** | No | no API | — | — |
| **Skin temperature** | No | no sensor API (only a factory-test temp service + an untested generic sensor wrapper) | — | — |
| **SpO2** | Yes | `subscribeSPO2` on demand (SpO2×1000+HR packed); firmware auto-samples every 30 min | On-watch | Yes |
| **Daytime stress (0–3 style)** | Yes (firmware's own score) | stress score live | On-watch | Yes |
| **Workout auto-detect / activity state** | Yes | `system.human_active_state` 0 rest / 1 exercise / 2 sleep; steps, sport_num, sport_time | On-watch | Yes |
| **Journal + LLM coach** | Yes | our chat path (Claude app action via Shortcuts) | Phone (Ask Claude) + watch chat page | Yes — e.g. "coach: strain 14.2, RHR 58, slept 6h10" sent as the question |
| **Health Monitor ranges** | Yes | RHR, SpO2, stress baselines over days | On-watch (needs persisted daily history in systemStorage) | Yes |
| ECG / AFib / BP / "WHOOP Age" | No | — | — | — |

Roughly two-thirds of WHOOP is reproducible; everything built on HRV (true Recovery, respiratory rate, real
Stress Monitor) is not, because the firmware never exposes beat-to-beat data. That is a hardware/firmware limit,
not a reverse-engineering gap — unless the un-pulled health apps (Heartrate/Sleep/Pressure) reveal a hidden
per-beat field (next step 1 below).

## Constraints that shape the design

- **Laptop-free runtime** (owner's rule): computation must happen on the watch (JS service) or the phone (Shortcuts).
  The rich history (TSDB) is only reachable over uRPC from a PC, so the laptop-free build uses **our own sampling**
  for history: the background service subscribes to HR at a chosen cadence, bins zone-seconds, records
  RHR/stress/SpO2/active-state snapshots, and persists a rolling 14-day daily summary in `systemStorage`.
- **Battery:** continuous 1 Hz optical HR costs real battery; the firmware's own cadence is 10 min HR / 30 min SpO2.
  Plan: sample at 1 Hz only while `human_active_state == 1` (exercise) for strain, else piggy-back on the firmware's
  periodic readings via `service.health.subscribeValueChange('heartrate.value')`.
- **Sensor arbitration:** the SDK sensor manager uses a fixed app-name priority table; a homebrew app must call
  `system.sensor` directly or borrow an existing name (`'Heartrate'`) [I].
- **Service lifetime:** our service is started by our app (not at boot); whether it survives app close / screen-off /
  reboot is untested — it determines whether all-day strain is practical.

## Recommended plan (small, testable steps)

1. **Pull + disassemble the health apps** (`/system/apps/com.realthread.{Heartrate,Sleep,Pressure,BloodOxygen,OnekeyHealthQuery,ActiveRecord}/app.prc`)
   — exact event fields, write cadence to TSDB, and the one question that matters: any per-beat/IBI field. (needs one
   laptop BLE window, read-only)
2. **Probe app** (`samples/health_probe`): subscribe HR/SpO2/stress/active-state for 5 min, log every field + timing to
   systemStorage, test the generic accelerometer/temperature wrapper, measure service lifetime after app close.
3. **Strain + readiness in `com.claude.usage`**: a "Body" page — today's strain, RHR, stress, SpO2, sleep proxy,
   readiness %, 14-day sparkline; computed on-watch; coach question one tap away via the existing ASK/chat.
4. Optional offline tier (laptop/cloud, not required): `tsdb_query` in `dfuture_client.py` → export a week of real
   sleep stages/HR for validating the on-watch estimates (NeuroKit2/HeartPy; `noop` formulas).

Licences: `ryanbr/noop` is PolyForm Noncommercial (fine for personal use); NeuroKit2/HeartPy/BangleApps MIT.

---


# Appendix A — WHOOP metrics, published math, open-source implementations (web research)

# WHOOP features, the known math, and open implementations we could reuse on the Noise ColorFit Pro 6 Max

Researched 2026-11-01. Legend: **[P]** = WHOOP published it, **[3P]** = third party / reverse-engineered, **[I]** = my inference.
WHOOP's exact formulas are proprietary. Everything below is either what WHOOP has said publicly or a documented open approximation.

## 0. What our watch can give us (constraint check)

| Signal | Noise CF Pro 6 Max | Evidence |
|---|---|---|
| Heart rate (PPG, ~1 Hz live, periodic background) | yes | retail spec ([Reliance](https://www.reliancedigital.in/product/noise-colorfit-pro-6-max-smartwatch-jet-black-mizv7r-9677790)); DFUTURE cmds 30500/30503 `HEART_RATE_REALTIME_DATA {heartRate}` (repo `docs/dfuture-protocol.md`) |
| SpO2 | yes | retail spec; `bloodOxygenAutoRate` setting in repo docs |
| Stress (vendor score) | yes | Noise page; cmd 30200 `FITNESS_REALTIME_STRESS` |
| Sleep stages (vendor) | yes | `com.realthread.Sleep` |
| Accelerometer / steps / workouts | yes | `SPORT_REAL_TIME_DATA` |
| Beat-to-beat RR / IBI or raw PPG | **unknown, not seen** on the DFUTURE channel | none found; the `HrvDataModel` / `TemperatureModel` / `RespiratoryDataModel` names in `docs/protocol.md` belong to the **Creek** SDK (the wrong branch) and prove nothing for this watch |
| Skin temperature | **unconfirmed / probably absent**. No spec sheet lists it, and the only hit is a generic `app_list` "body temperature 5" enum | [Smartprix](https://smartprix.com/smartwatches/noise-colorfit-pro-6-max-smartwatch-ppd1g5y3kkpb), repo `docs/applets.md:151` |
| ECG | no | |

**The key question:** do the on-watch JS apps (PersimWear/JerryScript) get a sensor API with raw PPG or IBI? Bangle.js does: `Bangle.setHRMPower` plus raw `HRM-raw` samples, and its [HRV app](https://github.com/espruino/BangleApps/tree/master/apps/HRV) computes RMSSD on the watch from them. If ours does not, HRV, respiratory rate and a real Recovery score are out of reach.

## 1. WHOOP metrics: inputs, math, sampling, and whether a consumer PPG watch can approximate them

| Metric | What WHOOP says it computes | Inputs and sampling needed | Consumer-PPG approximation |
|---|---|---|---|
| **Strain (0–21)** | Logarithmic cardiovascular load from time in personal HR zones (zones set from max HR). 21 = max HR held for 24 h, so unreachable in practice. Bands: 0–9 light, 10–13 moderate, 14–17 high, 18–21 all-out. Muscular load added from Strength Trainer logging. [P] [WHOOP Strain 101](https://www.whoop.com/au/en/thelocker/how-does-whoop-strain-work-101), [Ask us anything: Strain](https://www.whoop.com/ax/es/thelocker/ask-us-anything-strain/) | HR at about 1 Hz (sparser works), RHR, HRmax (Tanaka 208−0.7·age, or observed p99.5) | **Yes, with 1 Hz HR.** Open recipe (NOOP `StrainScorer`): %HRR = (HR−RHR)/(HRmax−RHR). Edwards-style 5-zone TRIMP (weights 1–5 at 50/60/70/80/90 %HRR) × minutes. `strain = 21·ln(TRIMP+1)/ln(7201)`, where 7201 = 5×1440+1, the 24 h ceiling. Banister alternative per minute: x·0.64·e^(1.92x) (men), x·0.86·e^(1.67x) (women) |
| **Recovery % (0–100, red <34, yellow 34–66, green ≥67)** | Built from HRV (sleep), RHR, sleep performance and respiratory rate (4.0 also uses SpO2 and skin temp), each against a personal baseline. [P] [Recovery 101](https://whoop.com/thelocker/how-does-whoop-recovery-work-101), [community](https://www.community.whoop.com/t/what-is-the-recovery-score-and-how-is-it-calculated/107) | Nightly RMSSD (needs **IBI**), nightly RHR, resp rate (needs IBI or raw PPG), sleep duration and need | **Partial.** NOOP open proxy: robust z-score of each term against an EWMA baseline, weights HRV 0.55, RHR 0.20, sleep 0.15, resp 0.05, skin-temp 0.05 (renormalised when a term is missing), then a logistic with k=1.6 and offset so Z=0 gives about 58 %, WHOOP's population mean. **Without IBI we lose the dominant HRV term.** An RHR+sleep-only score is possible but weak |
| **HRV** | RMSSD in ms (`hrv_rmssd_milli`). Computed in 5-min windows stepping every 30 s through the night, wake removed, weighted toward the last slow-wave stage ("dynamic average... weighted towards your last SWS"). The popular "last 5 min of SWS" claim has no primary source. [P/3P] [community](https://community.whoop.com/t/hrv-extreme-spikes/6472/31), [gneta](https://www.gneta.app/blog/hrv-on-the-wrist-compared), [podcast 194](https://www.whoop.com/ie/en/thelocker/podcast-194-understanding-heart-rate-variability-and-its-performance-potential/) | **Beat-to-beat IBI** (ms resolution; PPG ≥25 Hz, ideally ≥64 Hz) | **No from 1 Hz HR**: averaged bpm destroys beat-to-beat differences. Yes if raw PPG or IBI is available, and acceptable during sleep only. Wrist PPG RMSSD vs ECG: low bias but moderate-to-high error variance asleep, poor awake ([Sarhaddi 2022 PLoS ONE](https://doaj.org/article/34fb89f222484216a6137308576182c5)) |
| **Resting HR** | HR during sleep (lowest-stable / SWS-weighted). [P] | 1 Hz HR during sleep | **Yes.** e.g. the lowest rolling 5–10-min mean, or the mean during vendor "deep" epochs [I] |
| **Respiratory rate** | Breaths/min during sleep, from cardiac signal modulation (RSA). Members are mostly 13–18 rpm. Within about 1 rpm of PSG. [P] [WHOOP RR](https://www.whoop.com/thelocker/what-is-respiratory-rate-normal), [validation post](https://ww2.whoop.com/thelocker/how-well-whoop-measures-sleep) | IBI series (RSA, 0.15–0.4 Hz) or raw PPG amplitude, baseline and frequency modulation | **No from 1 Hz HR. Yes with IBI or raw PPG** (Charlton's RIIV/RIAV/RIFV methods) |
| **Sleep stages** | Wake/Light/SWS/REM from HR, HRV, resp rate and motion. An ML model trained against PSG technician labels (Berryhill 2020 JCSM; HR within about 1 bpm, RR about 1 rpm). [P] [PubMed](https://pubmed.ncbi.nlm.nih.gov/32043961/) | Accelerometer + HR (+ IBI for better REM/SWS split) | **Use the watch's own stages.** Open HR+accel models reach about 90 % sleep/wake and about 72 % wake/NREM/REM (Walch 2019). Light vs deep is the weakest split |
| **Sleep need / debt** | Need = baseline (learned over about 28 d) + recent strain + sleep debt − naps. The API splits it the same way: `baseline_milli`, `need_from_sleep_debt_milli`, `need_from_recent_strain_milli`, `need_from_recent_nap_milli`. [P] [How much sleep do I need](https://www.whoop.com/us/en/thelocker/how-much-sleep-do-i-need), [community](https://www.community.whoop.com/t/how-do-i-adjust-the-sleep-needed-parameters/8638) | Nightly total sleep, day strain | **Yes.** NOOP `SleepDebt`: 14-night window, 55 % of unmet need carries forward, no surplus |
| **Sleep performance** | May 2025 redesign: Hours vs Needed + Consistency + Efficiency + Sleep Stress (weights not published). The old score was hours/need only. [P/3P] [G&W 2025](https://gadgetsandwearables.com/2025/05/05/whoop-new-sleep-score-metric/), [new sleep metrics](https://www.whoop.com/thelocker/understand-everything-that-makes-a-great-nights-sleep-with-new-sleep-metrics) | Stages, times, HR during sleep | **Yes** (except "sleep stress" without IBI, where HR elevation can stand in [I]) |
| **Sleep consistency** | Similarity of sleep/wake times over a rolling 4 days, naps included. [P] [WHOOP](https://whoop.com/thelocker/new-feature-sleep-consistency-why-we-track-it) | Bed and wake timestamps | **Yes** (e.g. overlap of asleep-minute masks across days [I]) |
| **Sleep efficiency** | Asleep ÷ in-bed (member average about 94 %). [P] [podcast 14](https://www.whoop.com/thelocker/podcast-14-sleep-director-analytics-emily-capodilupo/) | Vendor stages | **Yes** |
| **Skin temperature** | Surface temperature during sleep, shown as deviation from baseline (4.0+ hardware). [P] [Health Monitor](https://www.whoop.com/thelocker/health-monitor-feature/) | Thermistor | **Not feasible if the sensor is absent** (likely) |
| **Blood oxygen** | Nightly SpO2 from red+IR LEDs (4.0+); normal 95–100 %. [P] | Red/IR PPG | **Yes, via the vendor SpO2 readings** (spot or periodic; resolution unknown) |
| **Health Monitor** | Dashboard of RHR, HRV, RR, SpO2 and skin temp, each flagged green/yellow/red when outside the personal range. No fixed thresholds published. [P] [WHOOP](https://www.whoop.com/thelocker/health-monitor-feature/) | Nightly vitals plus about 30-day baselines | **Partial**: RHR + SpO2 (+ HRV/RR only with IBI). Flag rule e.g. abs(z) > 2 vs a 30-day robust baseline [I] |
| **Stress Monitor (0–3)** | Live HR and HRV vs a 14-day baseline. 0–1 calm, 1–2 alert, 2–3 highly activated. [P/3P] [WHOOP](https://www.whoop.com/thelocker/introducing-stress-monitor-a-new-way-to-monitor-manage-stress/), [the5krunner](https://the5krunner.com/2023/03/29/new-whoop-stress-monitor/) | HR (1 Hz) + short-window RMSSD, motion gating | **Partial**: an HR-only z-score (motion-gated) works. NOOP: `stress = 3/(1+e^(−(z_HR − z_RMSSD)))`. The watch's own stress number could be used instead |
| **Strain Coach / target** | Recommended strain range for the day from Recovery: green pushes higher, red lower. Formula not published. [P/3P] [Strain Coach](https://www.whoop.com/thelocker/strain-coach/) | Recovery + live strain | **Yes**: a lookup or linear map of Recovery to a target band [I] |
| **Workout auto-detect** | Continuous HR + motion; the activity is logged up to 20 min after it ends. [P] [WHOOP](https://www.whoop.com/ae/en/thelocker/how-whoop-detects-and-labels-your-workouts-activities/) | HR + accel | **Yes**: the watch has its own sport records, or flag sustained runs over 50 % HRR lasting more than 10 min [I] |
| **Journal / Monthly Assessment** | Yes/no behaviour log. Each behaviour's effect on Recovery is estimated while adjusting for sleep, workouts and other behaviours. Needs at least 5 yes and 5 no in 90 days. [P] [MPA](https://www.whoop.com/thelocker/monthly-performance-assessment) | Daily behaviour flags + Recovery | **Yes, offline**: per-behaviour regression in Python. Input via iPhone Shortcuts or a form |
| **WHOOP Coach (LLM)** | GPT-4-based chat over the member's data (2023). [3P] [AthleTech](https://athletechnews.com/?p=98848) | Daily summaries | **Yes**: daily JSON summary into a Claude call from the laptop or cloud |
| 5.0/MG extras (May 2025) | Healthspan / WHOOP Age (9 metrics, Buck Institute), Blood Pressure Insights (cuff-calibrated), Heart Screener ECG (MG only). [P] [press](https://www.whoop.com/press-center/whoop-unveils-5.0-MG) | ECG electrodes, cuff calibration | ECG not feasible. BP not credible. "Age" is a toy on our signals |

## 2. Open-source implementations

| Repo | License | Lang | Computes | Inputs | Maturity (stars / last push) | (a) on-watch JS | (b) laptop/cloud |
|---|---|---|---|---|---|---|---|
| [ryanbr/noop](https://github.com/ryanbr/noop), `Packages/StrandAnalytics` | **PolyForm Noncommercial 1.0** | Swift (+ Kotlin twin; ported from a Python `server/ingest/app/analysis/*.py`) | The best open WHOOP-like stack: `StrainScorer` (Edwards/Banister TRIMP → log scale), `RecoveryScorer` (z+logistic), `HRVAnalyzer` (RMSSD/SDNN, Malik 20 % ectopic filter, 300–2000 ms), `SleepStager` (30 s epochs, Cole-Kripke cross-check, percentile classifier + physiology rules), `SleepDebt`, `DaytimeStress`, `StressIndex` (Baevsky), resp rate | HR 1 Hz, RR intervals, accel, resp channel | 1,988★ / 2026-10 | **Port the formulas** (small, closed-form, no deps). Licence: personal use is OK; do not copy code into anything commercial | Re-implement in Python from the comments |
| [OpenStrap/edge](https://github.com/OpenStrap/edge) + [protocol](https://github.com/OpenStrap/protocol) | AGPL-3.0 | Dart | WHOOP 4/5/MG + Oura decoder; recovery, strain, sleep, stress breathing (`lib/compute/*`) | Vendor BLE streams | 851★ / 2026-11 | Reference only | Reference |
| [b-nnett/goose](https://github.com/b-nnett/goose), [johnmiddleton12/wearable](https://github.com/johnmiddleton12/wearable), [bWanShiTong/reverse-engineering-whoop-post](https://github.com/bWanShiTong/reverse-engineering-whoop-post), [christianmeurer/whoop-reader](https://github.com/christianmeurer/whoop-reader) (MIT) | mostly none | Rust/Py | WHOOP BLE protocol RE (the original "openwhoop" repo is gone) | — | 2.7k / 319 / 247 / 17★ | n/a | Protocol reference only |
| [neuropsychology/NeuroKit2](https://github.com/neuropsychology/NeuroKit) | MIT | Python | PPG cleaning and peaks, `hrv()` (time, frequency, nonlinear), Kubios-style artifact correction, RSA, EDR | Raw PPG/ECG or peak indices | 2.4k★ / active | no | **Primary HRV engine** if we get raw PPG or IBI |
| [paulvangentcom/heartrate_analysis_python](https://github.com/paulvangentcom/heartrate_analysis_python) (HeartPy) | MIT | Python | PPG peak detection (noise-robust), RMSSD, breathing rate | Raw PPG | 1.2k★ / 2025-12 | Algorithm is simple enough to port to JS | yes |
| [Aura-healthcare/hrv-analysis](https://github.com/Aura-healthcare/hrv-analysis) | GPL-3.0 | Python | Outlier and ectopic removal, interpolation, time/frequency HRV from RR | RR list | 463★ / 2026-10 | no | yes |
| [PGomes92/pyhrv](https://github.com/PGomes92/pyhrv) | BSD-3 | Python | Full HRV toolbox | NNI / R-peaks | 342★ / 2026-06 | no | yes |
| [espruino/BangleApps](https://github.com/espruino/BangleApps): `HRV`, `hrvtracking`, `bthrv`, `sleeplog`, `sleepphasealarm` | MIT | **JavaScript (Espruino)** | On-watch RMSSD from raw PPG (rolling average → peaks → RMSSD); nightly HRV baseline; sleep log from motion | Raw PPG at about 50 Hz, accel | 581★ / active | **Closest template for watch JS** (Espruino ≈ JerryScript constraints) | — |
| [ojwalch/sleep_classifiers](https://github.com/ojwalch/sleep_classifiers) + [PhysioNet sleep-accel](https://www.physionet.org/content/sleep-accel/) | code: **no licence**; data ODC-By | Python | Wake/NREM/REM from Apple Watch HR + accel + circadian proxy (LR, RF, kNN, NN) | HR (PPG bpm) + accel + steps | 225★ | Features are portable | yes; validate our pipeline |
| [jiemingyou/sleep-stage-prediction-bst](https://github.com/jiemingyou/sleep-stage-prediction-bst) | none | Python | CatBoost staging on the Walch data | same | 10★ / 2023 | no | example |
| [cbrnr/sleepecg](https://github.com/cbrnr/sleepecg) | BSD-3 | Python | Pretrained sleep staging from heartbeat times (trained on MESA/SHHS) | Beat times (ECG, or PPG peaks [I]) | 142★ / active | no | yes, **if IBI is available** |
| [OxWearables/asleep](https://github.com/OxWearables/asleep) | Academic, non-commercial | Python | Sleep/wake + stages from raw wrist accel | Raw accel (≥30 Hz) | 57★ / active | no | yes, if raw accel can be pulled |
| [ghammad/pyActigraphy](https://github.com/ghammad/pyActigraphy) | GPL-3.0 | Python | Cole-Kripke, Sadeh, Crespo sleep/wake; circadian metrics (IS/IV/RA) | Activity counts | 168★ / active | Cole-Kripke is a 7-tap filter, trivial in JS | yes |
| [wadpac/GGIR](https://github.com/wadpac/GGIR) | Apache-2.0 | R | van Hees sleep detection, activity intensity | Raw accel | 150★ / active | no | yes |
| [peterhcharlton/RRest](https://github.com/peterhcharlton/RRest) | custom (GPL-like) | MATLAB | 300+ respiratory-rate-from-PPG/ECG algorithms | Raw PPG/ECG | 195★ / 2023 | no | Reference for porting |
| [GoldenCheetah/GoldenCheetah](https://github.com/GoldenCheetah/GoldenCheetah) `src/Metrics/TRIMPPoints.cpp`, `Banister.cpp`, `PMCData.cpp` | GPL-2.0 | C++ | Banister, Zonal (Edwards) and Lucia TRIMP; CTL/ATL/TSB (fitness/fatigue) | HR stream | 2.3k★ / active | Formulas are tiny | yes |
| [GoldenCheetah/sweatpy](https://github.com/GoldenCheetah/sweatpy) | MIT | Python | Endurance metrics (power-centric) | power/HR | 79★ / 2022 (stale) | no | partial |
| PAIesque ([F-Droid](https://f-droid.org/packages/org.ojrandom.paiesque/), codeberg.org/ojrandom) | MIT | Kotlin | Banister TRIMP, PAI-like weekly score, nightly RMSSD, RHR from Gadgetbridge DB | Gadgetbridge HR/HRV | small | Formula reference | — |
| [Gadgetbridge](https://codeberg.org/Freeyourgadget/Gadgetbridge) | AGPL-3.0 | Java | Stores the HRV, stress, PAI and sleep score the **device** reports (Zepp OS etc.); does not compute them itself | — | 4.6k★ | n/a | DB schema reference |
| Body Battery clones | — | — | **None credible found.** Firstbeat is proprietary | — | — | — | Build from the TRIMP drain + sleep/HRV recharge [I] |

**Validation datasets:** [PhysioNet sleep-accel](https://www.physionet.org/content/sleep-accel/) (Apple Watch HR + accel + PSG, open). [DREAMT](https://physionet.org/content/dreamt/) (Empatica E4 64 Hz BVP, ACC, temp, IBI + PSG, about 100 subjects, credentialed access). MESA via NSRR (actigraphy + PSG, data-use agreement). PPG-DaLiA (UCI; wrist PPG + accel + ECG during activities, for HR/IBI under motion). WESAD (UCI; wrist BVP/EDA/temp, stress labels).

## 3. Official WHOOP API (developer.whoop.com, v2): data-model reference only

Source: [developer.whoop.com/api](https://developer.whoop.com/api), [v1→v2 migration](https://developer.whoop.com/docs/developing/v1-v2-migration). OAuth scopes: `read:recovery|cycles|workout|sleep|profile|body_measurement`.

- **Cycle** (`/v2/cycle`; wake → end of next sleep): `score{strain, kilojoule, average_heart_rate, max_heart_rate}`
- **Recovery** (`/v2/recovery`, `/v2/cycle/{id}/recovery`): `score{user_calibrating, recovery_score, resting_heart_rate, hrv_rmssd_milli, spo2_percentage, skin_temp_celsius}`
- **Sleep** (`/v2/activity/sleep`, UUID ids): `score{respiratory_rate, sleep_performance_percentage, sleep_consistency_percentage, sleep_efficiency_percentage, stage_summary{total_in_bed/awake/no_data/light_sleep/slow_wave_sleep/rem_sleep_time_milli, sleep_cycle_count, disturbance_count}, sleep_needed{baseline_milli, need_from_sleep_debt_milli, need_from_recent_strain_milli, need_from_recent_nap_milli}}`
- **Workout** (`/v2/activity/workout`): `score{strain, average_heart_rate, max_heart_rate, kilojoule, percent_recorded, distance_meter, altitude_gain_meter, altitude_change_meter, zone_durations{zone_zero..zone_five_milli}}`; `sport_name`
- No raw HR, IBI, ECG or journal endpoints. **Adopt these shapes as our own daily JSON schema.**

## 4. Feasibility verdict

| WHOOP feature | (i) 1 Hz HR + accel + vendor sleep/SpO2/stress | (ii) needs raw PPG or IBI from the watch | (iii) not feasible |
|---|---|---|---|
| Day Strain / workout strain / HR-zone time | **Yes** (Edwards TRIMP → log; can run on-watch in JS) | — | — |
| Muscular strain (strength) | Rough (rep counting from accel) | — | WHOOP-grade, no |
| Resting HR (sleep) | **Yes** | — | — |
| Sleep stages | **Yes** (vendor stages; optionally re-score offline with a Walch-style model) | Better REM/SWS split | — |
| Sleep need, debt, efficiency, consistency, performance | **Yes** | "Sleep stress" component | — |
| Strain Coach target | **Yes** (from our Recovery proxy) | — | — |
| Workout auto-detect | **Yes** | — | — |
| SpO2 trend in Health Monitor | **Yes** (vendor SpO2) | — | — |
| Stress (0–3) | **Approximate** (HR-z, motion-gated; or the vendor stress value) | True HR+HRV version | — |
| Recovery % | **Weak proxy only** (RHR + sleep + strain balance) | **Yes**: the HRV-dominant z-logistic (NOOP weights) | — |
| HRV (nightly RMSSD) | **No** | **Yes** (sleep windows only; NeuroKit2/HeartPy offline, Bangle-style RMSSD on-watch) | — |
| Respiratory rate | **No** | **Yes** (RSA from IBI, or PPG modulation) | — |
| Skin temp deviation | — | — | **Not feasible** unless a thermistor exists (unconfirmed, probably absent) |
| ECG / AFib Heart Screener, BP Insights | — | — | **Not feasible** |
| Journal impact, LLM Coach | **Yes** (offline Python regression + Claude over daily JSON) | — | — |
| Healthspan / WHOOP Age | Toy only | — | Credible version, no |

**Bottom line:** with what the watch exposes today (1 Hz HR, accel, vendor sleep, SpO2, stress) we can rebuild Strain, Strain Coach, Sleep need/debt/performance, RHR, the auto-detect, SpO2 trends, the Journal analysis and the Coach. Recovery, HRV, respiratory rate and a real Stress score all depend on getting beat-to-beat intervals or raw PPG out of the watch, so that is the RE task to chase next. Check the PersimWear JS sensor API and the DFUTURE health-sync payloads for an RRI/HRV/PPG array. Skin temp and ECG are out.


# Appendix B — What this watch exposes to a homebrew app (firmware/SDK analysis)

# Health data on the ColorFit Pro 6 Max: what a homebrew JS app and the PC can get (for WHOOP-style metrics)

Read-only analysis, 2026-11-01. Sources: `docs/sdk-modules.md`, `docs/dfuture-protocol.md` (§7.5, §8, §9),
`docs/watch-app-api.md` §7, `PROGRESS.md` (live 2026-11-01), disassembly in `SCRATCH/ancs/dis/{launcher,lib}/*.txt`
and `SCRATCH/ui/out/timer_*.txt` (`SCRATCH` = session scratchpad 885a1433…). Citation: `lib/X.js@0xF +k` = function at
0xF in `watch-dump/system/lib/js/X.js`, bytecode offset k; `L/<file>@0xF` = launcher blob. [C] read from bytecode/doc,
[I] inferred, [?] open. The system health apps (Heartrate, Sleep, Pressure, BloodOxygen, OnekeyHealthQuery,
ActiveRecord, FactoryTest) are **not pulled**, so everything below comes from the launcher and the SDK libs that talk
to them.

## TL;DR
* **Live HR: yes, about 1 Hz, as a bpm integer only.** `require('system.sensor').subscribeHeartRate({callback})` gives
  `e.heartRate`. `service.health.subscribeValueChange({datatype:'heartrate.value'})` relays the same value through the
  dcm `health` pool. **No PPG, IBI, RR-interval or HRV value is exposed anywhere** (grep for ppg/ibi/rri/rr_/hrv/rmssd/sdnn/beat
  over 59 launcher + 32 SDK + Timer/Calc snapshots finds nothing) [C absence]. So true RMSSD is **not possible**.
* **SpO2 on demand: yes** (`subscribeSPO2`). **Stress: yes, as a firmware score 0-100** that comes in through a channel
  named "BloodPressure" (`dbp` = stress, `sbp` = HR) [I strong]. The algorithm is opaque, inside the firmware.
* **No skin temperature and no respiratory rate API.** The accelerometer is reachable only through a legacy, uncalled
  SDK wrapper (`sensor.js`, pool `sens`), which is untested [?].
* **History (sleep stages, HR series, SpO2, stress, steps) lives in FlashDB TSDB tables that no JS code reads.** There
  is no tsdb API in any snapshot [C absence]. **The PC can read all of it** with uRPC `tsdb_query` or a raw file pull.
* **Verdict:** compute WHOOP-like metrics **offline (laptop/cloud)** from TSDB plus live HR. On the watch, only show
  results pushed back. Recovery has to use resting HR, sleep and the firmware stress score as an HRV proxy.

## 1. Live sensors reachable from JS

| Signal | API (evidence) | Rate / payload | Tag |
|---|---|---|---|
| Heart rate | `require('system.sensor').subscribeHeartRate({callback})` / `unsubscribeHeartRate(obj)` (lib/sensorControl.js@0x10d8 +50..61) | callback `e.heartRate`. Accepted range 30..220. sensorControl writes it to dcm `health/heartrate.value = {hrValue,timeStamp}` only if ≥1000 ms since the last write (@0x1160 +0..105) → **≤1 Hz** | [C] payload. [I] the native rate is ~1 Hz |
| HR (relay) | `require('service.health').subscribeValueChange({datatype:'heartrate.value', callback})`, `unsubscribeValueChange(obj)` (L/modules/heartrate.js@0x118 +379..398, @0x548 +0..5) | callback `e.changevalue` (@0x528 +3) | [C] |
| PPG raw / IBI / RR / HRV | none | — | [C absence] |
| SpO2 | `system.sensor.subscribeSPO2({callback})` (sensorControl@0x1260 +50..61) | `e.spo2` packs **SpO2×1000 + HR**. Valid SpO2 70..100 → dcm `health/spo2.value {spo2Value,timeStamp}`. HR part → `heartrate.value` (@0x12e8 +0..122) | [C] |
| Stress ("Pressure" app) | `system.sensor.subscribeBloodPressure({callback})` (sensorControl@0xf50 +50..61). Users `Pressure`/`OneMeasurePV`/`PressureService`, sensor type `PV` | `e.dbp` 0..100 → dcm `health/pressure.value {pvValue,timeStamp}`. `e.sbp` 30..220 → `heartrate.value` as HR (@0xfd8 +0..119). The phone receives 30204 `{score,grade}` | [C] fields. [I] dbp = stress score, sbp = HR. [?] algorithm (PPG/HRV based is likely but unproven) |
| Sensor arbitration | lib/sensorControl.js `openSensor(dcm, userName, channel)` / `closeSensor(dcm, userName, on)` (exports @0x30 +352..389). Priority table @0x30 +170..350: SportHR/SportSPO grade 0. Heartrate, Breathe, BloodOxygen, Pressure, OneMeasure* grade 1. Bolt 2. HeartrateService 3, BloodOxygenService 4, PressureService 5. Holder in dcm `health/SensorStatus {appGrade,appName,type}` (@0xa68 +32..54). Mode switch: `system.emq.send({hub:'sensor_hr_mode', channel, data:{mode:0 or 26}})` (@0x580) | `openSensor` indexes `userPriorityTable[userName].Grade`, so an **unknown app name throws**. A homebrew app must borrow a known name (e.g. `'Heartrate'`) or call `system.sensor` directly | [C] table. [I] consequence |
| Auto-measure schedule | sensorControl@0x5f8 +6..20, +144..174: reads SS `heartAutoRate`, `bloodOxygenAutoRate`. Service delay regexes for minutes `/^(0\|10\|20\|30\|40\|50)$/` (HR, @0x4f0) and `/^(0\|30)$/` (SpO2, @0x510) | firmware auto HR **every 10 min**, auto SpO2 **every 30 min**, when enabled (continuous mode: SS `heartContinuousRate`, protocol §8.1) | [I] |
| Activity state | `require('dcm').Open('system').getItem('system.human_active_state')` (L/modules/heartrate.js@0x610 +48..55) | 0 = rest, 1 = cardio/exercise, 2 = sleep (it picks `msg_rest`/`msg_cardio`/`msg_sleep` thresholds, @0x610 +99..113) | [C] read, [I] meaning |
| Accelerometer / gyro / temp / steps (legacy) | lib/sensor.js: `getAccelerometerData()` (@0x2090 → `dcm.Open('sens').getItem('accedata')`, default `[0,0,0]`), `open/close/setAccelerometerSameplePeriod`, `on…Change`. Same for Gyroscope, Magnetometer, **Temperature**, Humidity, Barometer, Light, Proximity, HeartRate, TVOC, Noise, StepCounter, Force, SPO2. emq channels `sens.0..13` (HR = `sens.8`, @0x30 +873), pool `sens` (+903), cmd ids 0x301.. (ACCE ON/ID/OFF/PERIOD = 769/770/772/773 … SPO2 977..981) | **Nobody requires `'sensor'`** in any snapshot. It is a generic RT-Thread template. Whether pool `sens` is populated on this firmware is unknown | [C] code. [?] works |
| Skin temperature | only `app://com.realthread.FactoryTest#service/temperature.js` started at boot (L/pages/startUpAnima@0xa60) and the legacy `sensor.js` temp channel. secondScreen `temperature/maxTemp/minTemp` is **weather** (C→F conversion, L/modules/secondScreen) | — | [?] (probably factory/board temperature) |
| Respiratory rate | none. `Breathe`/BreathingTraining borrows the **HR** sensor (priority table `Breathe: {Type:'HR'}`) = guided breathing | — | [C] |
| Wear detection | `require('system.wear').getStatusSync().status == 'off'` (L/pages/mainWindow@0x22f0 +250..256). `wear.onStatusChange(obj)` / `offStatusChange` (L/modules/lockscreenmanager@0x1d8 +34) | on/off | [C] |
| Steps / workout today | `service.health.getValueSync({datatype:'target.steps'})`, `'target.sport_num'`, `'target.sport_time'`, plus `subscribeValueChange` with the same datatypes (L/f09ba8f1.bin@0x260 +10..97, @0x4b0 +23..30). Goals in SS `target.target_steps` etc. | today's totals | [C] |
| Phone link | `service.health.getValueSync({datatype:'mobile.connect'})` → `'connect'`/`'disconnect'` (L/modules/secondScreen@0xc28) | — | [C] |

`service.health` methods seen in the launcher and SDK: `getValueSync`, `subscribeValueChange`, `unsubscribeValueChange`, and
nothing else [C]. Datatypes seen: `heartrate.value`, `target.steps`, `target.sport_num`, `target.sport_time`, `mobile.connect`.
Others (`spo2.value`, `pressure.value`) are probably valid, because they are keys of the same dcm `health` pool [I].

## 2. Stored history and how an app can read it

| Store | Contents | JS-readable? |
|---|---|---|
| dcm pool `health` (`require('system.dcm').getItemSync({pool:'health',key})`) | `heartrate.value {hrValue,timeStamp}`, `spo2.value {spo2Value,timeStamp}`, `pressure.value {pvValue,timeStamp}`, `SensorStatus`, `SPOWranStatus` (Timer onExit), `target.steps/calorie/distance` (protocol §8.1) | **yes, latest value only** [C] |
| SystemStorage (global `systemStorage.getItem`) | `heartrate.hrTodayLimitObject {average,max,min,resting}HeartRate`, `heartRateZone[6]`, `userPhysicalInfo{height,weight,gender,birthday}`, `heartAutoRate`, `heartContinuousRate`, `stressAutoRate`, `bloodOxygenAutoRate`, `heartrate.msg_*` alert thresholds (defaults: cardio high 150, rest 40-120, sleep 40-120; L/modules/heartrate.js@0x30 +43..78), `heartrate.tsdb_time = 3600` (set at boot, L/pages/mainWindow@0x9a0 +66..72; meaning [?]) | **yes** [C keys from protocol §8.1 and bytecode]. Whether nested values come back as objects or strings is [?] |
| TSDB `/data/share/system/<table>` (FlashDB TSL, UBJSON values) | `activity_heartRate` d = bpm int. `activity_sleep` d = `{type,awake,eye_move,light_sleep,deep_sleep,score,grade,enter/exit_sleep_stamp,times,states[{timestamp,value}]}` with **value 0 awake / 1 REM / 2 light / 3 deep**. `activity_spo2` d = int. `activity_stress` d = `{score,measureType}`. `activity_motion` d = `{sT,sL[],cL[],dL[]}` per minute (steps/cal/dist). `heartRate_highest/lowest`, `"activity_strength "` (trailing space), `activity_duration`, `activity_status`, `sports_record/graph/pace/spo2/section_run/section_swim` (schemas [?]) | **no API.** No `tsdb`/query call in any JS. `system_db` in Timer is only `dcm.Open('system')` (timer_app.js.dis, `onChange('system.timingState')`). `pm.getFileSystemManager()` is used only for `readdirSync`/`accessSync`, and no binary read is seen [C absence; ? whether raw file read is possible] |

The HR TSDB cadence is not documented. It is probably one record per auto-measure (10 min), or denser in continuous
mode [?]. The stress scale is 0-100 (`dbp` gate 0 < x ≤ 100) [C], and `grade` banding is [?].

## 3. Background execution
* A third-party service **works**: `app.serviceStart({uri:'app://com.claude.usage#service/usageService.js'})` ran, and the
  service received pushes (PROGRESS.md "Live 2026-11-01") [C]. Declare it in app.json `service:[{path,when:"manual"}]`.
  Lifecycle: `onCreate/onStartCommand/onDestory` (timerService) [C].
* Timers: global `setTimeout/setInterval` (25/7 files) and `require('system.schedule').set({timeout, callback, repeat})`
  / `.clear(obj)` (sensorControl@0x998 +17..35: `timeout:10, repeat:false`. warnPage passes `ms/1000` → **seconds**) [C shape, I units].
* **No boot autostart for us.** startUpAnima@0xa60 starts a hardcoded list of 20 system URIs [C]. Whether our service
  survives app exit, screen-off/sleep or a reboot is [?] and must be tested.
* Night HR sampling: holding `subscribeHeartRate` all night keeps the PPG LED on continuously. Expect a large battery
  cost (firmware default is a spot reading every 10 min) [I]. It still gives only ~1 Hz bpm, which is useless for RMSSD.
  The better approach: turn on SS `heartContinuousRate`/`heartAutoRate` and harvest TSDB from the PC.

## 4. What the PC/phone can read (uRPC, `docs/dfuture-protocol.md` §8)
| Route | Gives |
|---|---|
| app msg ActiveRecord **30300** `{}` (gate) → `tsdb_query` UBJSON `{path:"/data/share/system/<table>",from,to,index,count:-1}` (page while `buf_is_full`); `tsdb_query_count` | full history of every table above. **Not yet implemented in `scripts/dfuture_client.py`** [C absence] |
| raw file pull of `/data/share/system/<table>` (`dfuture_client.py --ble pull` already pulled watch-dump) + FlashDB TSL parser (`TSL0`, 4 KiB sectors, UBJSON) | same data, offline, no gate [I] |
| `svc_dcm_get {"pool":"health","keys":[…]}` | today's totals and latest HR/SpO2/stress values [C for target.*; I for the rest] |
| `svc_systemstorage_get` | `hrTodayLimitObject` (incl. **resting HR**), zones, user profile, auto-rate switches |
| live: Heartrate **30500** `{enable:1,speak:0}` → W→P **30503** `{heartRate}`. BloodOxygen **30700** → 30701/30702. Pressure **30200** → **30204** `{score,grade}` | real-time streams for a laptop logger (bpm only) |

## 5. Verdict: WHOOP metric → this watch
| Metric | Data available | Where to compute | Blockers |
|---|---|---|---|
| Strain (HR-zone time / TRIMP) | **approx.** 1 Hz live HR while sampling. Otherwise TSDB HR (10-min or continuous) + `sports_graph`. Zones/profile in SS | offline (best). On-watch JS possible while a service holds the HR sensor | sparse HR outside workouts. Battery if sampled continuously |
| Recovery (HRV/RMSSD + RHR + RR + sleep) | **approx. only.** RHR yes (`restingHeartRate`, nightly min HR, `heartRate_lowest`). Sleep yes. HRV **no** (no IBI/PPG). Resp rate **no**. Firmware stress score as HRV proxy | offline | no beat-to-beat data. Opaque stress algorithm |
| Sleep stages | **yes** (`activity_sleep.states` 0-3 + durations + score) | offline (TSDB). Not readable by JS | the stager is firmware/phone (`libsleep_stage_algorithm.so` in NoiseFit) |
| Sleep need / debt | **yes** (derived: nightly durations + strain) | offline | none beyond the stages |
| Daytime stress | **yes** (firmware score 0-100: `activity_stress`, live `pressure.value`/30204) | either | not HRV-transparent |
| SpO2 | **yes** (on demand, auto every 30 min, `activity_spo2`) | either | — |
| Skin temperature | **no** (no API. FactoryTest/legacy `sens` temp unproven) | — | hardware/API absent [?] |
| Respiratory rate | **no** | — | absent |
| Steps / calories | **yes** (`target.*` live, `activity_motion` per minute) | either | — |

## 6. Next steps (ordered)
1. Pull `/system/apps/com.realthread.{Heartrate,Sleep,Pressure,BloodOxygen,OnekeyHealthQuery,ActiveRecord,FactoryTest}/app.prc`
   and disassemble the services (`heartrateService.js`, `sleepService.js`, `pressureService.js`, `spo2Service.js`,
   `temperature.js`) to confirm the native event fields, TSDB write cadence, and any hidden per-beat field.
2. Add `tsdb_query` (+30300 gate) or a TSL parser for pulled files to `dfuture_client.py`. Dump one week of every table.
3. Probe app on the watch: `require('sensor').getAccelerometerData()`, `getTemperature()`, and log `Object.keys` of a
   `subscribeHeartRate` event (check for undocumented RR fields). Measure the service lifetime after app exit.
