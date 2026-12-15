"""
Central configuration for the AquaSync AI layer.

One place for every tunable value, so the rest of the code carries no magic numbers.
Secrets (e.g. an LLM API key) are read from the environment, never stored here.

DATA CONTRACT
-------------
Every data source in this project -- the live ESP32 logger, the research dataset
loader, and the benchmark simulator -- produces the SAME tidy table so the feature,
model, and recommendation code never needs to know where the data came from:

    t         float   time in seconds (monotonic)
    ph        float   measured pH (0 = sensor fault / no signal)
    dose      float   dosing input: base/alkaline flow (research data) OR
                      base-pump duty 0..1 (ESP32). Normalised to [0,1] by the loader.
    label     int     ground truth: 0 normal, 1 anomaly (synthetic/benchmark only;
                      the live logger writes -1 = "unlabelled")
    scenario  str     where the label came from: normal / spill / sensor_fault /
                      dose_fault / drift   (free text; 'live' for real logs)
"""
import os

# ---- Unified data contract ----
SCHEMA = ["t", "ph", "dose", "label", "scenario"]

# ---- ESP32 controller (the edge device) ----
ESP32_BASE_URL  = os.environ.get("AQUASYNC_ESP32_URL", "http://192.168.4.1")
STATE_ENDPOINT  = ESP32_BASE_URL + "/api/state"
CMD_ENDPOINT    = ESP32_BASE_URL + "/api/cmd"
POLL_INTERVAL_S = 1.0

# ---- pH limits (match the firmware) ----
PH_SETPOINT   = 7.0
PH_BAND_LOW   = 6.5            # controller target band (configurable per partner)
PH_BAND_HIGH  = 8.5
PH_LEGAL_LOW  = 5.5            # fixed legal alarm, independent of the band
PH_LEGAL_HIGH = 9.0

# ---- Feature engineering ----
WINDOW = 15                   # rolling window length in samples

# ---- Baseline rule detector (the bar the AI must beat) ----
RULE_PH_RATE        = 0.25    # |d(pH)/dt| above this (per sample) = "sudden change"
RULE_NO_RESPONSE_PH = 0.02    # pH barely moved while dosing hard = "no response"
RULE_DOSE_HIGH      = 0.85    # dose this high (normalised) counts as "dosing hard"

# ---- Anomaly model ----
MODEL_CONTAMINATION = 0.03    # expected anomaly fraction in (mostly-normal) training
MODEL_RANDOM_STATE  = 42

# ---- Research dataset (authentic, cited) ----
# Terzi, E., Bonassi, F., Farina, M., & Scattolini, R. (2021). "Learning model
# predictive control with long short-term memory networks." Int. J. Robust
# Nonlinear Control. Dataset: "pH reactor dataset", Politecnico di Milano,
# Zenodo record 3956067 (https://doi.org/10.5281/zenodo.3956067).
# Files: PH_U*.csv (input = alkaline flow u), PH_Y*.csv (output = pH y),
# one column per experiment, 2000 samples each.
DATASET_DIR = os.path.join(os.path.dirname(__file__), "data", "ph_reactor_raw")

# ---- Paths ----
DATA_DIR  = os.path.join(os.path.dirname(__file__), "data")
MODEL_DIR = os.path.join(os.path.dirname(__file__), "models")
OUT_DIR   = os.path.join(os.path.dirname(__file__), "output")
for _d in (DATA_DIR, MODEL_DIR, OUT_DIR):
    os.makedirs(_d, exist_ok=True)

# ---- LLM recommendations (optional; controller never depends on it) ----
LLM_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
LLM_MODEL   = os.environ.get("AQUASYNC_LLM_MODEL", "claude-haiku-5-5")
