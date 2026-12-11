/*
  ============================================================
   AquaSync AI  -  pH calibration sketch v1.0
   Developer: Muhammad Akmal Fahmi Bin Mohd Fairus (IIUM)
  ============================================================
   What it does
     - Reads the pH board on D35 (through the 10k/20k divider)
     - Shows live millivolts, and whether the reading is STABLE
     - Captures your pH 6.86 and pH 4.01 buffer readings
     - Checks the result against the pH 9.18 buffer
     - Prints the two lines to paste into AquaSync_ESP32.ino

   How to use
     1. Upload this sketch (Wi-Fi and Blynk are not needed).
     2. Serial Monitor: 115200 baud, line ending "Newline".
     3. Probe in pH 6.86 buffer -> wait for STABLE -> type 7, Enter
     4. Rinse -> probe in pH 4.01 -> wait for STABLE -> type 4, Enter
     5. Rinse -> probe in pH 9.18 -> wait for STABLE -> type 9, Enter
     6. Copy the two printed lines into section 3 of AquaSync_ESP32.ino
        and upload the main code again.

   Commands:  7 = capture 6.86   4 = capture 4.01   9 = check with 9.18
              r = start again    h = help

   Pumps and aerator are held OFF the whole time.
  ============================================================
*/

// ---------- pins (same as AquaSync_ESP32 v1.2) ----------
const int  PIN_PH   = 35;   // pH board Po -> 10k/20k divider -> D35
const int  PIN_ACID = 2;    // relay IN1 (held off)
const int  PIN_BASE = 4;    // relay IN2 (held off)
const int  PIN_AER  = 13;   // MOSFET (held off)
const bool RELAY_ACTIVE_LOW = true;   // same setting as the main code

// ---------- buffer values (printed on your sachets) ----------
const float BUF_MID  = 6.86;
const float BUF_LOW  = 4.01;
const float BUF_HIGH = 9.18;

// ---------- stability check ----------
const int   HIST = 10;            // 10 readings x 0.5 s = 5 s window
const float STABLE_SPAN_MV = 6;   // max - min inside the window

float hist[HIST];
int   histCount = 0;
int   histIdx   = 0;

float mvMid = NAN;   // reading in pH 6.86
float mvLow = NAN;   // reading in pH 4.01

unsigned long lastSample = 0;
unsigned long lastPrint  = 0;

// ------------------------------------------------------------
void relayOff(int pin) {
  digitalWrite(pin, RELAY_ACTIVE_LOW ? HIGH : LOW);
}

// Median-filtered millivolt reading (same method as the main code)
float readMv() {
  const int N = 21;
  int v[N];
  for (int i = 0; i < N; i++) { v[i] = analogReadMilliVolts(PIN_PH); delayMicroseconds(300); }
  for (int i = 1; i < N; i++) {
    int k = v[i], j = i - 1;
    while (j >= 0 && v[j] > k) { v[j + 1] = v[j]; j--; }
    v[j + 1] = k;
  }
  long sum = 0;
  for (int i = 5; i < N - 5; i++) sum += v[i];
  return sum / (float)(N - 10);
}

float histMean() {
  float s = 0;
  for (int i = 0; i < histCount; i++) s += hist[i];
  return histCount ? s / histCount : NAN;
}

float histSpan() {
  if (histCount == 0) return 9999;
  float lo = hist[0], hi = hist[0];
  for (int i = 1; i < histCount; i++) { if (hist[i] < lo) lo = hist[i]; if (hist[i] > hi) hi = hist[i]; }
  return hi - lo;
}

bool isStable() { return histCount >= HIST && histSpan() <= STABLE_SPAN_MV; }

bool calibrated() { return !isnan(mvMid) && !isnan(mvLow) && fabs(mvMid - mvLow) > 1; }

float phFromMv(float mv) {
  return BUF_MID + (mv - mvMid) * (BUF_MID - BUF_LOW) / (mvMid - mvLow);
}

// ------------------------------------------------------------
void printHelp() {
  Serial.println();
  Serial.println(F("=== AquaSync pH calibration ==="));
  Serial.println(F("7 = capture pH 6.86   4 = capture pH 4.01   9 = check with pH 9.18"));
  Serial.println(F("r = start again       h = this help"));
  Serial.println(F("Rinse the probe in distilled water between buffers."));
  Serial.println(F("Wait until the line says STABLE before typing a command."));
  Serial.println();
}

void printResult() {
  float diff    = mvLow - mvMid;                  // usually positive on this board
  float mvPerPh = fabs(diff) / (BUF_MID - BUF_LOW);

  Serial.println();
  Serial.println(F("=========== CALIBRATION RESULT ==========="));
  Serial.printf("pH 6.86 reading : %.1f mV\n", mvMid);
  Serial.printf("pH 4.01 reading : %.1f mV\n", mvLow);
  Serial.printf("Difference      : %.1f mV  (%.1f mV per pH unit)\n", diff, mvPerPh);

  if (fabs(diff) < 100) {
    Serial.println(F("WARNING: difference is too small. The probe may be dry, old or"));
    Serial.println(F("not in the buffer. Soak it in storage solution 1 hour, then redo."));
  } else if (fabs(diff) > 700) {
    Serial.println(F("WARNING: difference is unusually large. Check the buffers are"));
    Serial.println(F("the right ones and the readings were STABLE, then redo."));
  } else {
    Serial.println(F("Looks good: difference is in the normal range (100-700 mV)."));
  }
  if (diff < 0) {
    Serial.println(F("Note: your board gives lower mV in acid. That is fine, the"));
    Serial.println(F("main code handles either direction."));
  }

  Serial.println();
  Serial.println(F("Copy these two lines into section 3 of AquaSync_ESP32.ino:"));
  Serial.println(F("------------------------------------------"));
  Serial.printf("float PH_MV_AT_686 = %.1f;   // pH 6.86 buffer\n", mvMid);
  Serial.printf("float PH_MV_AT_401 = %.1f;   // pH 4.01 buffer\n", mvLow);
  Serial.println(F("------------------------------------------"));
  Serial.println(F("Optional: put the probe in pH 9.18, wait for STABLE, type 9."));
  Serial.println(F("=========================================="));
  Serial.println();
}

void capture(char cmd) {
  if (histCount < HIST) {
    Serial.println(F(">> Still collecting readings. Wait a few seconds."));
    return;
  }
  if (!isStable()) {
    Serial.printf(">> Not stable yet (moving %.1f mV). Wait for STABLE, then try again.\n", histSpan());
    return;
  }
  float m = histMean();
  if (m < 300 || m > 3050) {
    Serial.println(F(">> Signal is at the limit. Adjust the blue knob nearest the BNC"));
    Serial.println(F("   (in pH 6.86) until the reading is about 1650 mV, then capture."));
    return;
  }

  if (cmd == '7') {
    mvMid = m;
    Serial.printf(">> Captured pH 6.86 = %.1f mV\n", mvMid);
    if (mvMid < 1300 || mvMid > 2000)
      Serial.println(F("   Tip: around 1650 mV is ideal. You can turn the BNC-side knob and recapture."));
    if (isnan(mvLow)) Serial.println(F("   Next: rinse, put the probe in pH 4.01, wait for STABLE, type 4."));
  } else if (cmd == '4') {
    mvLow = m;
    Serial.printf(">> Captured pH 4.01 = %.1f mV\n", mvLow);
    if (isnan(mvMid)) Serial.println(F("   Next: rinse, put the probe in pH 6.86, wait for STABLE, type 7."));
  } else if (cmd == '9') {
    if (!calibrated()) { Serial.println(F(">> Capture 6.86 and 4.01 first.")); return; }
    float ph  = phFromMv(m);
    float err = ph - BUF_HIGH;
    Serial.printf(">> pH 9.18 buffer reads as pH %.2f (error %+.2f)\n", ph, err);
    if (fabs(err) <= 0.2) Serial.println(F("   PASS: calibration is accurate across the range."));
    else if (fabs(err) <= 0.5) Serial.println(F("   OK for the demo, but rinse and redo 6.86 / 4.01 for better accuracy."));
    else Serial.println(F("   FAIL: redo the calibration. Check buffers are fresh and readings STABLE."));
    return;
  }
  if (calibrated() && (cmd == '7' || cmd == '4')) printResult();
}

// ------------------------------------------------------------
void setup() {
  // outputs off first, so nothing runs while booting
  relayOff(PIN_ACID); relayOff(PIN_BASE);
  pinMode(PIN_ACID, OUTPUT); pinMode(PIN_BASE, OUTPUT);
  relayOff(PIN_ACID); relayOff(PIN_BASE);
  pinMode(PIN_AER, OUTPUT); digitalWrite(PIN_AER, LOW);

  Serial.begin(115200);
  delay(300);
  analogReadResolution(12);
  analogSetPinAttenuation(PIN_PH, ADC_11db);
  printHelp();
}

void loop() {
  unsigned long now = millis();

  if (now - lastSample >= 500) {
    lastSample = now;
    hist[histIdx] = readMv();
    histIdx = (histIdx + 1) % HIST;
    if (histCount < HIST) histCount++;
  }

  if (now - lastPrint >= 1000 && histCount > 0) {
    lastPrint = now;
    float m = histMean();
    Serial.printf("pH mV %7.1f | %s", m,
                  histCount < HIST ? "collecting" : (isStable() ? "STABLE    " : "settling  "));
    if (calibrated()) Serial.printf(" | pH %.2f", phFromMv(m));
    else              Serial.print(" | pH --- (not calibrated)");
    if (m > 3050)     Serial.print(" | AT MAX: probe dry? or turn BNC-side knob");
    else if (m < 300) Serial.print(" | NO SIGNAL: check Po wire and power");
    Serial.println();
  }

  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r' || c == ' ') continue;
    if (c == '7' || c == '4' || c == '9') capture(c);
    else if (c == 'r' || c == 'R') { mvMid = NAN; mvLow = NAN; Serial.println(F(">> Cleared. Start again with pH 6.86 (type 7).")); }
    else if (c == 'h' || c == 'H') printHelp();
    else Serial.println(F(">> Unknown command. Type h for help."));
  }
}
