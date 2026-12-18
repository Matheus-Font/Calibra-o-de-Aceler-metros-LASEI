# Calibração-de-Acelerômetros-LASEI: dados e programas

Dados, *firmware* e notebook Jupyter do relatório de estágio **Desenvolvimento de um excitador de vibração de baixo custo baseado em alto-falante para a calibração de acelerômetros MEMS por comparação** (Matheus e Silva Fontenele, Engenharia Elétrica, UFRGS, 2026). O estágio foi feito no Laboratório de Sistemas Eletroeletrônicos Inteligentes (LASEI), com orientação do Prof. Dr. Tiago Oliveira Weber e supervisão do Prof. Dr. Alexandre Balbinot.

Os dois dispositivos usam um ESP32 e um MPU-6050:

- **Dispositivo 1 (D1):** padrão de transferência. Foi calibrado em uma bancada de vibração profissional, por comparação com um acelerômetro piezoelétrico de referência com certificado de calibração, e em seis posições em relação à gravidade.
- **Dispositivo 2 (D2):** calibrado no excitador de baixo custo por comparação com o D1, segundo a ISO 16063-21.

## Conteúdo

| Pasta | O que tem |
|---|---|
| `firmware/` | *firmware* de gravação usado nos dois dispositivos (versão 2.1) |
| `calibracao_D1/` | registros, cadernos e resultados da calibração do D1 |
| `calibracao_D2/` | caderno de aquisição e análise, registros e resultados da calibração do D2 |

## Firmware

`firmware/calibracao_mpu6050_v2_1/calibracao_mpu6050_v2_1.ino`, para a Arduino IDE com placa ESP32 e as bibliotecas Adafruit MPU6050 e Adafruit Unified Sensor.

- MPU-6050 em I2C a 400 kHz, amostragem de 200 Hz, faixa de ±2 g e filtro digital na configuração 2 (banda de 94 Hz).
- Pela serial, a 921600 baud, envia uma linha `META` com a configuração, o cabeçalho e uma linha por amostra no formato `t_us,ax_g,ay_g,az_g,temp_c`.
- A gravação começa e termina pelo botão no GPIO 4 ou pela serial (`I` inicia e `P` para).

A versão 2.1 só acrescenta o comando pela serial à versão 2, usada na calibração do D1. A medição é a mesma.

## Calibração do D1 (`calibracao_D1/`)

| Ensaio | Caderno | Registros |
|---|---|---|
| A: resposta em frequência a 1 g | `ensaio_A_v3.ipynb` | `MPU_Eixo{X,Y,Z}R{1,2,3}.csv` e `VV_Eixo{X,Y,Z}R{1,2,3}.csv` |
| B: linearidade de amplitude a 20 Hz | `ensaio_B_v3.ipynb` | `MPU_G_R{1,2,3}.csv`, `VV_G_R1.csv` e `VV_G_R3.csv` |
| C: varredura contínua de 100 a 50 Hz a 1 g | `ensaio_C_v3.ipynb` | `MPU_100to50R{1,2}.csv` e `VV_100to50R{1,2}.csv` |
| D: equação de caracterização | `ensaio_D_equacao.ipynb` | resultados dos Ensaios A, B e E |
| E: fator de escala e viés pela gravidade | `ensaio_E_gravidade.ipynb` | `Estatico1.csv` a `Estatico6.csv` |

- `MPU_*.csv` são as leituras do D1, e `VV_*.csv`, os registros do controlador da bancada (VibrationVIEW) com a aceleração da referência. A correção da referência pelo certificado é feita nos cadernos. `MPU_EsttX.csv` é um registro estático avulso do D1.
- `equacao_final_MPU.ipynb` monta a equação final, eixo por eixo (`equacoes_MPU.json`), e `Resumo.ipynb` resume a calibração (`resumo_calibracao.json`). Os parâmetros do D1 usados na calibração do D2 estão em `resumo_calibracao.json`.
- `aquisicao_calibracao.ipynb` grava o D1 pela serial, e `mpu_calib.py` reúne as funções usadas nos cadernos dos ensaios.
- Os cadernos leem os arquivos da própria pasta. O Ensaio D usa os resultados dos Ensaios A, B e E, que devem ser rodados antes.
- Os demais `.csv`, `.json` e `.png` são resultados e figuras gerados pelos cadernos.

## Calibração do D2 (`calibracao_D2/`)

`aquisicao_e_analise_D1_D2.ipynb` grava o D1 e o D2 ao mesmo tempo, em duas portas seriais, com um monitor ao vivo que já mostra o D1 corrigido pela equação dele. No mesmo caderno, a análise faz o estático do D2, a razão *A*₂/*A*₁ em cada patamar, a qualidade do movimento segundo a ISO 16063-21, a sensibilidade *S*₂(*f*) com incerteza e a equação final do D2.

Em `dados_D2/` estão os registros do ensaio dinâmico (`D1_Eixo*` e `D2_Eixo*`, três repetições com cada eixo do D2 na vertical, em 24/11/2026) e do estático do D2 (`D2_Estatico1` a `D2_Estatico6`, seis posições, em 27/11/2026). Também estão as saídas da análise: figuras (`D2_*.png`), tabelas (`D2_*.csv`) e a equação do D2 (`calibracao_D2.json`).

O caderno está salvo com a análise desses registros, que são os resultados do relatório. A célula da aquisição não foi rodada.

### Como usar

Na montagem, o D1 fica fixo de lado nos suportes laterais, com o eixo X na vertical, e o D2 fica na morsa, ao lado, com o eixo da vez na vertical.

1. Instale as bibliotecas: `pip install pyserial numpy pandas scipy matplotlib`.
2. Preencha a célula **Configuração** (portas, `PASTA` e as distâncias `DX_CM` e `Z1_CM` medidas na montagem) e rode as células **Configuração** e **Funções**.
3. Para uma nova calibração, use uma `PASTA` nova e grave uma corrida por vez com `adquirir('EixoX')`, `adquirir('EixoY')`, `adquirir('EixoZ')` e `adquirir('Estatico')`, como descrito no início do caderno.
4. Rode as células da **Análise**. Para refazer a análise do relatório, pule a aquisição e mantenha `PASTA = Path('dados_D2')`.
