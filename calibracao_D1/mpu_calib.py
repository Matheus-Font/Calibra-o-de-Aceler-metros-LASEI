"""
mpu_calib.py - funcoes comuns aos Ensaios A, B, C e D (calibracao do MPU-6050 por comparacao, ISO 16063-21).

Deixe este arquivo na MESMA pasta dos notebooks e dos CSVs. Tudo que e igual nos quatro notebooks mora aqui:
certificado da referencia, leitura dos arquivos, demodulacao (lock-in), segmentacao e estatistica.
"""
import re
import glob
import numpy as np
import pandas as pd
from scipy import signal, optimize, stats, odr

VERSAO = '3.3'                                # confira nos notebooks; mude junto ao editar este arquivo

# ---------------------------------------------------------------- configuracao fixa
FS = 200.0                                    # taxa de amostragem programada no firmware (Hz)
NIVEL_CONF = 0.95                             # nivel de confianca das incertezas expandidas
SENS_VV_CONFIG_mV_g = 9.84                    # sensibilidade DIGITADA no VibrationVIEW para a referencia (mV/g)
COL_EIXO = {'X': 'ax_g', 'Y': 'ay_g', 'Z': 'az_g'}   # eixo -> coluna do CSV do MPU

# ---------------------------------------------------------------- certificado MTS 260529-A-1451
CERT_INFO = {'numero': '260529-A-1451', 'sensor': 'MEAS 2256A-10, s/n 11385', 'data': '2026-05-29',
             'laboratorio': 'MTS Sistemas do Brasil (CGCRE CAL 0669, ISO/IEC 17025)',
             'sens_100Hz_mV_g': 9.84, 'f_min_Hz': 10.0, 'f_max_Hz': 9000.0}
CERT = pd.DataFrame({
    'f_Hz':     [10, 12.5, 16, 20, 25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800,
                 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000, 9000],
    'erro_pct': [2.69, 2.49, 2.39, 2.09, 1.79, 1.79, 1.00, 0.60, 0.40, 0.20, 0.00, -0.10, -0.60, -0.80, -1.00,
                 -1.30, -1.60, -1.79, -2.09, -2.39, -2.39, -2.69, -2.89, -2.89, -2.89, -2.69, -1.99, -0.70,
                 1.40, -1.89, -1.20],
    'U_pct':    [1.8] + [1.6] * 20 + [1.7] * 7 + [2.2] * 3,
})


def sens_ref(f):
    """Sensibilidade real da referencia em f (mV/g), interpolada em log(f); fora da faixa mantem a borda."""
    e = np.interp(np.log10(f), np.log10(CERT.f_Hz), CERT.erro_pct)
    return CERT_INFO['sens_100Hz_mV_g'] * (1 + e / 100)


def fator_ref(f):
    """a_verdadeira = a_VV * fator_ref(f): corrige o nivel do VibrationVIEW pela sensibilidade real da referencia."""
    return SENS_VV_CONFIG_mV_g / sens_ref(f)


def U_ref(f):
    """Incerteza expandida do certificado em f (k=2, %)."""
    return np.interp(np.log10(f), np.log10(CERT.f_Hz), CERT.U_pct)


# ---------------------------------------------------------------- leitura dos arquivos
def lista_arquivos(padrao, pasta='.'):
    """Indexa os CSVs da pasta que casam com a regex 'padrao' (grupos nomeados: fonte, eixo, rep)."""
    rx = re.compile(padrao, re.IGNORECASE)
    linhas = []
    for c in sorted(glob.glob(f'{pasta}/*.csv')):
        m = rx.search(c.replace('\\', '/'))
        if m:
            d = {k: v.upper() for k, v in m.groupdict().items() if v is not None}
            d['rep'] = int(d['rep'])
            d['caminho'] = c
            linhas.append(d)
    arq = pd.DataFrame(linhas)
    if arq.empty:
        raise FileNotFoundError(f'Nenhum CSV com o padrao {padrao!r} em "{pasta}".')
    return arq


def le_mpu(caminho):
    """Le um CSV do MPU (cabecalho '#', colunas t_us, ax_g, ay_g, az_g). Devolve t (s), acc {col: g}, fs_ef, faixa_g."""
    meta = {}
    with open(caminho) as f:
        for linha in f:
            if not linha.startswith('#'):
                break
            for item in linha.lstrip('#').strip().split(','):
                if '=' in item:
                    k, v = item.split('=', 1)
                    meta[k.strip()] = v.strip()
    m = re.search(r'(\d+(?:[.,]\d+)?)', meta.get('faixa_acc', ''))
    faixa_g = float(m.group(1).replace(',', '.')) if m else 2.0
    df = pd.read_csv(caminho, comment='#')
    df.columns = [c.strip() for c in df.columns]
    t = (df['t_us'].values - df['t_us'].values[0]) / 1e6
    acc = {c: df[c].values.astype(float) for c in COL_EIXO.values()}
    fs_ef = 1 / np.diff(t).mean()                 # taxa real segundo o micros() do ESP32
    return t, acc, fs_ef, faixa_g


def le_vv(caminho):
    """Le um Time History do VibrationVIEW exportado em locale brasileiro (; e virgula decimal)."""
    df = pd.read_csv(caminho, sep=';', decimal=',', quotechar='"')
    df.columns = [c.strip() for c in df.columns]
    return df.loc[:, ~df.columns.str.startswith('Rear')]


def eixo_excitado(acc):
    """Letra do eixo com maior RMS AC (o que esta vibrando)."""
    rms = {e: np.std(v - pd.Series(v).rolling(int(FS), center=True, min_periods=1).mean().values)
           for e, v in acc.items()}
    col = max(rms, key=rms.get)
    return [k for k, v in COL_EIXO.items() if v == col][0]


# ---------------------------------------------------------------- demodulacao
def lock_in(y, fs, f):
    """Amplitude de pico da senoide de frequencia f em y (demodulacao em quadratura com janela de Hanning)."""
    n = len(y)
    tt = np.arange(n) / fs
    w = np.hanning(n)
    w = w / w.mean()
    i = 2 * np.mean(y * w * np.cos(2 * np.pi * f * tt))
    q = 2 * np.mean(y * w * np.sin(2 * np.pi * f * tt))
    return np.hypot(i, q)


def frequencia_fina(y, fs, f_chute=None):
    """Frequencia da fundamental: periodograma -> grade fina -> refinamento local (resolve o pico de largura 1/T)."""
    n = len(y)
    T = n / fs
    f_esp, pot = signal.periodogram(y * np.hanning(n), fs, scaling='spectrum')
    if f_chute is None:
        f0 = f_esp[np.argmax(pot)]
    else:
        k = (f_esp > 0.7 * f_chute) & (f_esp < 1.3 * f_chute)
        f0 = f_esp[k][np.argmax(pot[k])]
    df = 1.0 / T
    grade = np.linspace(max(f0 - df, 0.05), f0 + df, 201)
    f_best = grade[int(np.argmax([lock_in(y, fs, f) for f in grade]))]
    r = optimize.minimize_scalar(lambda f: -lock_in(y, fs, f), bounds=(f_best - df / 50, f_best + df / 50),
                                 method='bounded')
    return r.x


def amplitude_patamar(x, fs, f_chute=None):
    """Frequencia e amplitude de pico (g) de um trecho estacionario: remove DC, acha f, demodula."""
    y = x - x.mean()
    f0 = frequencia_fina(y, fs, f_chute)
    return f0, lock_in(y, fs, f0)


# ---------------------------------------------------------------- segmentacao
def envelope_rms(x, fs, janela_s=0.5):
    """Envelope RMS movel de x sem a componente lenta (gravidade); so serve para achar ligado/desligado e degraus."""
    n = max(int(janela_s * fs), 1)
    x_ac = x - pd.Series(x).rolling(n, center=True, min_periods=1).mean().values
    return np.sqrt(pd.Series(x_ac ** 2).rolling(n, center=True, min_periods=1).mean().values)


def blocos(mascara, fs, dur_min):
    """Trechos contiguos de True com duracao > dur_min, como lista de (i_ini, i_fim)."""
    d = np.diff(mascara.astype(int))
    ini = np.where(d == 1)[0] + 1
    fim = np.where(d == -1)[0] + 1
    if mascara[0]:
        ini = np.r_[0, ini]
    if mascara[-1]:
        fim = np.r_[fim, len(mascara)]
    return [(a, b) for a, b in zip(ini, fim) if (b - a) / fs > dur_min]


def patamares_ligado(x, fs, limiar_g=0.05, dur_min=5.0):
    """Patamares = trechos em que o envelope fica acima do limiar (mesa ligada) por mais de dur_min."""
    return blocos(envelope_rms(x, fs) > limiar_g, fs, dur_min)


def patamares_degraus(x, fs, limiar_g=0.05, janela_s=2.0, tol_plato=0.04, tol_salto=0.03, dur_min=6.0):
    """Patamares de amplitude estavel; um degrau de nivel quebra o trecho mesmo sem a mesa parar."""
    env = envelope_rms(x, fs)
    n = max(int(janela_s * fs), 3)
    s = pd.Series(env)
    nivel = s.rolling(n, center=True, min_periods=1).median().values
    varia = s.rolling(n, center=True, min_periods=1).std().values
    esq = s.rolling(n, min_periods=1).median().values
    dir_ = s[::-1].rolling(n, min_periods=1).median().values[::-1]
    estavel = ((nivel > limiar_g) & (varia / np.maximum(nivel, 1e-9) < tol_plato)
               & (np.abs(dir_ - esq) / np.maximum(nivel, 1e-9) < tol_salto))
    return blocos(estavel, fs, dur_min)


def nucleo(a, b, fs, margem_s=1.5, nucleo_s=15.0):
    """Janela central de um patamar (a, b): corta margem_s em cada ponta e limita a nucleo_s no meio."""
    m = int(margem_s * fs)
    a, b = a + m, b - m
    meio, meia = (a + b) // 2, int(nucleo_s * fs / 2)
    return max(a, meio - meia), min(b, meio + meia)


def niveis_vv(df, por='Frequency', frac_fim=0.4, frac_ativo=0.1, tol_conv=0.02, tol_dem=0.05):
    """Um nivel estabilizado por bloco de 'por' constante (Frequency no Ensaio A, Demand no B), ja corrigido pelo certificado."""
    chave = np.round(df[por].values.astype(float), 4)
    troca = np.r_[0, np.where(np.diff(chave) != 0)[0] + 1, len(chave)]
    lin = []
    for a, b in zip(troca[:-1], troca[1:]):
        g = df.iloc[a:b]
        if len(g) < 10:
            continue
        dem_pos = g.loc[g['Demand'] > 0, 'Demand']
        if dem_pos.empty:
            continue
        demanda = float(dem_pos.median())
        ativo = g[g['Control'] > frac_ativo * demanda]
        if len(ativo) < 10:
            continue
        ctrl = ativo['Control'].values
        fim = ctrl[int(len(ctrl) * (1 - frac_fim)):]          # ultimos 40 %: trecho estabilizado
        nivel = float(np.median(fim))
        f_vv = float(g['Frequency'].median())
        lin.append({'t_ini': float(g['Time'].iloc[0]) if 'Time' in g.columns else float(a),
                    'f_vv_Hz': f_vv, 'demanda_g': demanda, 'A_vv_g': nivel,
                    'A_ref_g': nivel * float(fator_ref(f_vv)),
                    'U_cert_pct': float(U_ref(f_vv)),
                    'convergiu': bool(fim.std() / max(nivel, 1e-9) < tol_conv and abs(nivel / demanda - 1) < tol_dem)})
    return pd.DataFrame(lin)


# ---------------------------------------------------------------- estatistica
def resumo(valores):
    """Media, sd, n, incerteza-padrao da media (u), graus de liberdade (nu), k (t de Student) e U = k.u."""
    v = np.asarray(valores, float)
    v = v[~np.isnan(v)]
    n = len(v)
    if n == 0:
        return dict(media=np.nan, sd=np.nan, n=0, u=np.nan, nu=0, k=np.nan, U=np.nan)
    if n == 1:
        return dict(media=v[0], sd=np.nan, n=1, u=np.nan, nu=0, k=np.nan, U=np.nan)
    sd = v.std(ddof=1)
    k = stats.t.ppf(0.5 + NIVEL_CONF / 2, n - 1)            # n=3 -> k=4,30 (nao 2!)
    return dict(media=v.mean(), sd=sd, n=n, u=sd / np.sqrt(n), nu=n - 1, k=k, U=k * sd / np.sqrt(n))


def welch(contribuicoes):
    """Combina pares (u_i, nu_i) em quadratura; k pela formula de Welch-Satterthwaite (GUM G.4). nu=inf para tipo B."""
    u = np.nan_to_num(np.array([c[0] for c in contribuicoes], float))
    nu = np.array([c[1] for c in contribuicoes], float)
    u_c = np.sqrt(np.sum(u ** 2))
    fin = np.isfinite(nu) & (nu > 0)
    termos = np.where(fin, u ** 4 / np.where(fin, nu, 1), 0.0)
    nu_eff = u_c ** 4 / termos.sum() if termos.sum() > 0 else np.inf
    k = stats.t.ppf(0.5 + NIVEL_CONF / 2, nu_eff) if np.isfinite(nu_eff) else stats.norm.ppf(0.5 + NIVEL_CONF / 2)
    return dict(u_c=u_c, nu_eff=nu_eff, k=k, U=k * u_c)


def reta_odr(x, y, sx, sy, pela_origem=False):
    """Regressao ortogonal y = a.x + b (ou y = a.x). Devolve a, ua, b, ub, residuos, R2."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    sx = np.maximum(np.asarray(sx, float), 1e-5)
    sy = np.maximum(np.asarray(sy, float), 1e-5)
    dados = odr.RealData(x, y, sx=sx, sy=sy)
    b0 = [float(np.median(y / x))]                 # chute vindo dos proprios dados (nao de 1,0)
    if pela_origem:
        out = odr.ODR(dados, odr.Model(lambda p, x: p[0] * x), beta0=b0).run()
        a, ua, b, ub = out.beta[0], out.sd_beta[0], 0.0, 0.0
    else:
        out = odr.ODR(dados, odr.Model(lambda p, x: p[0] * x + p[1]), beta0=b0 + [0.0]).run()
        a, ua, b, ub = out.beta[0], out.sd_beta[0], out.beta[1], out.sd_beta[1]
    res = y - (a * x + b)
    R2 = 1 - np.sum(res ** 2) / np.sum((y - y.mean()) ** 2)
    if out.info > 4 or not np.isfinite(ua):        # info > 4 = ODR parou sem convergir
        print(f'>>> ATENCAO: a regressao NAO convergiu ({out.stopreason}). Nao use este S/c.')
    return dict(a=a, ua=ua, b=b, ub=ub, res=res, R2=R2, nu=len(x) - (1 if pela_origem else 2), ok=out.info <= 4)


def H_dc(f, fc, n):
    """Resposta em frequencia normalizada em DC: H(0) = 1. Passa-baixas de ordem n (DLPF do MPU-6050)."""
    return 1.0 / np.sqrt(1 + (np.asarray(f, float) / fc) ** (2 * n))


def modelo_H(f, fc, n):
    """Resposta em frequencia normalizada em 20 Hz: passa-baixas de ordem n (aproxima MEMS + DLPF do MPU-6050)."""
    f = np.asarray(f, float)
    return np.sqrt((1 + (20.0 / fc) ** (2 * n)) / (1 + (f / fc) ** (2 * n)))


def alinha_escada(medidos, referencia, tol_rel=0.01, max_dif=3, ancora_topo=True):
    """Alinha uma escada de patamares medidos (em ORDEM DE EXECUCAO) aos degraus de referencia.

    Testa descartes/saltos preservando a ordem e prefere o alinhamento MAIS COMPLETO cujo residuo de
    reta fique abaixo de tol_rel x (maior nivel). Evita o erro classico de ordenar por amplitude: um
    patamar espurio no inicio desloca toda a escada e falsifica S e c.

    ATENCAO: com degraus IGUALMENTE ESPACADOS, deslocar a escada em um degrau da exatamente o mesmo
    residuo e muda so o intercepto - o criterio de residuo nao consegue decidir. Por isso, entre
    alinhamentos empatados (dentro de 20 %), vence o ancorado no topo (o controlador sempre comeca
    pelo degrau de 100 %). Os empates ficam em 'ambiguos' para voce inspecionar.

    Devolve dict com indices (iy, ix), rms, completo e a lista de alinhamentos ambiguos.
    """
    from itertools import combinations
    y, x = np.asarray(medidos, float), np.asarray(referencia, float)
    if abs(len(y) - len(x)) > max_dif:
        raise ValueError(f'{len(y)} patamares detectados contra {len(x)} degraus: diferenca grande demais; '
                         'ajuste a segmentacao antes de parear.')
    tol = tol_rel * float(np.max(x))
    if len(y) == len(x):                            # mesma quantidade: pareia 1:1 na ordem, sem descartar nada.
        a, b = np.polyfit(x, y, 1)                  # buscar descartes aqui so serve para "melhorar" o residuo
        return dict(iy=list(range(len(y))), ix=list(range(len(x))), S=a, c=b, completo=True, ambiguos=[],
                    rms=float(np.sqrt(np.mean((y - (a * x + b)) ** 2))))
    n_max, n_min = min(len(y), len(x)), max(3, min(len(y), len(x)) - max_dif)
    geral = None
    for n in range(n_max, n_min - 1, -1):
        cand = []
        for iy in combinations(range(len(y)), n):
            yy = y[list(iy)]
            for ix in combinations(range(len(x)), n):
                xx = x[list(ix)]
                a, b = np.polyfit(xx, yy, 1)
                cand.append((list(iy), list(ix), float(np.sqrt(np.mean((yy - (a * xx + b)) ** 2))), a, b))
        cand.sort(key=lambda c: c[2])
        melhor = cand[0]
        empate = [c for c in cand if c[2] <= melhor[2] * 1.2]          # residuo praticamente igual
        if ancora_topo:                                                 # desempate: escada comeca no degrau de 100 %
            topo = [c for c in empate if c[1][0] == 0 and c[0][0] == 0] or                    [c for c in empate if c[1][0] == 0] or [melhor]
            melhor = topo[0]
        if geral is None or melhor[2] < geral[2]:
            geral = melhor
        if melhor[2] <= tol:
            return dict(iy=melhor[0], ix=melhor[1], rms=melhor[2], S=melhor[3], c=melhor[4],
                        completo=(n == n_max), ambiguos=[c for c in empate if c[1] != melhor[1]])
    return dict(iy=geral[0], ix=geral[1], rms=geral[2], S=geral[3], c=geral[4], completo=False, ambiguos=[])
