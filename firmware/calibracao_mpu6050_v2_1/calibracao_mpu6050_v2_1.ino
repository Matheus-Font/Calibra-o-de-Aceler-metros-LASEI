/*
 * ============================================================
 *  Firmware de CALIBRAÇÃO — ESP32 + MPU-6050  (v2.1)
 *  Projeto de Diplomação — Matheus Fontenele
 *
 *  v2.1 = v2 + início/parada também pela serial, para gravar o D1 e o
 *  D2 juntos sem tocar nas placas montadas no excitador:
 *   'I' -> inicia a gravação (se estiver parada)
 *   'P' -> para a gravação (se estiver gravando)
 *  O botão continua funcionando igual. NADA da medição mudou: mesma
 *  fs (200 Hz), DLPF (94 Hz), faixa (±2 g), I2C, agendador e formato
 *  das linhas — a calibração do D1 continua valendo com este firmware.
 *
 *  Mudanças em relação à v1:
 *   - fs = 200 Hz (era 20 Hz — Nyquist de 10 Hz não cobria a matriz)
 *   - DLPF = 94 Hz (era 21 Hz — atenuava ~30% já em 20 Hz)
 *   - Agendador em micros() sem deriva (proxima += intervalo)
 *   - Timestamp REAL em µs por amostra (medição de jitter no Python)
 *   - Serial 921600 baud (115200 saturava ~70% a 200 linhas/s)
 *   - I2C 400 kHz (leitura ~0,4 ms; a 100 kHz eram ~1,5 ms)
 *   - Debounce não-bloqueante (delay(250) era vulnerável ao
 *     bounce de soltura do botão)
 *   - Linha META + cabeçalho CSV após START (autodocumentação)
 *
 *  Protocolo serial (para o script Python):
 *   PRONTO                          -> boot concluído
 *   START                           -> criar novo arquivo
 *   META,fw=v2,fs_alvo_hz=200,...   -> gravar como comentário/metadado
 *   t_us,ax_g,ay_g,az_g,temp_c      -> cabeçalho das colunas
 *   <dados CSV, 1 linha por amostra>
 *   STOP                            -> fechar o arquivo
 * ============================================================
 */

#include <Wire.h>
#include <Adafruit_MPU6050.h>
#include <Adafruit_Sensor.h>

Adafruit_MPU6050 mpu;

// ---------------- Configurações ----------------
const int      PINO_BOTAO   = 4;
const uint32_t INTERVALO_US = 5000;    // 5000 µs -> 200 Hz
const uint32_t BAUD         = 921600;
const uint32_t DEBOUNCE_MS  = 30;      // estabilidade mínima do botão

// ---------------- Estado ----------------
bool     gravando          = false;
bool     ultimaLeituraBtn  = HIGH;     // última leitura crua
bool     estadoEstavelBtn  = HIGH;     // estado após debounce
uint32_t ultimaMudancaMs   = 0;

uint32_t t0_us             = 0;        // início da gravação
uint32_t proximaAmostra_us = 0;        // agendador

void setup() {
  Serial.begin(BAUD);
  pinMode(PINO_BOTAO, INPUT_PULLUP);

  Wire.begin(21, 22);
  Wire.setClock(400000);               // I2C fast mode

  // begin() já lê o WHO_AM_I e valida 0x68 (MPU-6050)
  if (!mpu.begin()) {
    Serial.println("ERRO,MPU6050 nao encontrado (conferir cabos/endereco)");
    while (1) yield();
  }

  mpu.setAccelerometerRange(MPU6050_RANGE_2_G);   // melhor resolucao p/ ate 1 g
  mpu.setGyroRange(MPU6050_RANGE_250_DEG);        // documentado no checklist
  mpu.setFilterBandwidth(MPU6050_BAND_94_HZ);     // DLPF_CFG=2 -> casa com fs=200 Hz

  // Taxa interna do sensor mantida em 1 kHz (divisor = 0):
  // lendo a 200 Hz por polling, cada leitura pega uma amostra fresca
  // (<=1 ms de idade). Se o sensor gerasse a exatamente 200 Hz, os dois
  // relogios "bateriam" entre si, causando amostras duplicadas/puladas.
  mpu.setSampleRateDivisor(0);

  Serial.println("PRONTO");
}

void alternarGravacao() {
  gravando = !gravando;
  if (gravando) {
    Serial.println("START");
    Serial.println("META,fw=v2.1,fs_alvo_hz=200,faixa_acc=2g,faixa_gyr=250dps,"
                   "dlpf_hz=94,i2c_khz=400,taxa_interna_hz=1000");
    Serial.println("t_us,ax_g,ay_g,az_g,temp_c");
    t0_us = micros();
    proximaAmostra_us = t0_us;
  } else {
    Serial.println("STOP");
  }
}

void loop() {
  // ---------- Comando pela serial (v2.1): 'I' inicia, 'P' para ----------
  while (Serial.available()) {
    char c = Serial.read();
    if ((c == 'I' || c == 'i') && !gravando) alternarGravacao();
    else if ((c == 'P' || c == 'p') && gravando) alternarGravacao();
  }

  // ---------- Botão: debounce não-bloqueante por estabilidade ----------
  bool leitura = digitalRead(PINO_BOTAO);
  if (leitura != ultimaLeituraBtn) {
    ultimaMudancaMs = millis();        // houve transição: reinicia contagem
    ultimaLeituraBtn = leitura;
  }
  if ((millis() - ultimaMudancaMs) > DEBOUNCE_MS && leitura != estadoEstavelBtn) {
    estadoEstavelBtn = leitura;
    if (estadoEstavelBtn == LOW) {     // borda de descida confirmada
      alternarGravacao();
    }
  }

  if (!gravando) return;

  // ---------- Agendador de amostragem (sem deriva) ----------
  uint32_t agora = micros();
  if ((int32_t)(agora - proximaAmostra_us) >= 0) {
    // Mantém a taxa média exata: o próximo alvo avança um período fixo,
    // independente do atraso desta iteração.
    proximaAmostra_us += INTERVALO_US;

    // Se atrasou mais de um período inteiro (ex.: interferência de Wi-Fi),
    // realinha para evitar rajada de amostras coladas. O "buraco" fica
    // visível na análise de jitter do Python — que é o comportamento certo.
    if ((int32_t)(agora - proximaAmostra_us) > (int32_t)INTERVALO_US) {
      proximaAmostra_us = agora + INTERVALO_US;
    }

    sensors_event_t a, g, temp;
    mpu.getEvent(&a, &g, &temp);

    uint32_t t_rel = agora - t0_us;    // timestamp REAL da amostra (µs)

    Serial.print(t_rel);
    Serial.print(',');
    Serial.print(a.acceleration.x / 9.80665f, 6);
    Serial.print(',');
    Serial.print(a.acceleration.y / 9.80665f, 6);
    Serial.print(',');
    Serial.print(a.acceleration.z / 9.80665f, 6);
    Serial.print(',');
    Serial.println(temp.temperature, 2);
  }
}
