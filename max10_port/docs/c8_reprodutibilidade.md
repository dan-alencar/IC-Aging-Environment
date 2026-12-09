# C8 — reprodutibilidade do atraso da cadeia entre compilações

## O que já está medido (relatórios reais de caminho, build `gap50000` × `gap50001`, Slow 1200mV 85C)
Reproduzível com `python scripts/c8_compare.py src/sim/fixtures/path_gap50000.txt src/sim/fixtures/path_gap50001.txt`.

| | gap50000 | gap50001 |
|---|---|---|
| atraso da cadeia (launch → FF_sys) | 37,034 ns | 31,333 ns |
| posição das 50 LUTs | idêntica | idêntica |
| pinos usados (dataa/b/c/d) | 4 / 16 / 28 / 2 | 7 / 7 / 20 / 16 |
| estágios com pino trocado | — | 32 de 50 |
| diferença por **posição** / por **pino** / só por **rota** | — | 0 / −5,701 ns / 0 |

Conclusão: a trava de posição (C8) **funciona** — as 50 LUTs ficaram nos mesmos lugares — mas o Fitter ainda escolhe
**qual pino de entrada** cada LUT usa, e o atraso da célula depende do pino (média medida: `datad` ≈ 0,15 ns,
`datac` ≈ 0,28 ns, `dataa` ≈ 0,43 ns, `datab` ≈ 0,45 ns). Trocar o pino de 32 estágios deslocou o atraso em 5,7 ns.
O critério do relatório (dispersão < passo/4 = 24 ps) está a duas ordens de grandeza de ser atendido.
(Limite desta conclusão: são só dois builds. As 5 compilações abaixo dizem se isto se repete.)

## Como as 5 compilações respondem
```
python scripts/c8_sweep.py --quartus-bin "C:\altera_lite\25.1std\quartus\bin64"               # A: 5 builds, RTL fora do sensor muda
python scripts/c8_sweep.py --quartus-bin "..." --pin-mode 1                                   # B: variante experimental da cadeia
python scripts/c8_sweep.py --quartus-bin "..." --mode seed                                    # C (opcional): semente do Fitter
python scripts/c8_sweep.py --quartus-bin "..." --lock off                                     # D (opcional): SEM a trava, para comparar
```
Cada varredura compila N projetos (o primeiro sem alteração), gera o relatório de caminho de cada um e imprime a
comparação (posição, pinos, dispersão, de onde vem a diferença). Resultado em `output_files/sweep/<prefixo>comparacao.txt/.csv`.

## O que cada variante testa
- **A (rtl)** — o critério do relatório: mudanças fora do sensor (`ALARM_FILTER_SAMPLES` = 4,5,6,7,8) não podem mexer no atraso.
- **B (`--pin-mode 1`, EXPERIMENTAL)** — `CHAIN_PIN_MODE=1` liga as 4 entradas de cada LUT ao mesmo nó e usa `lut_mask = 16'h7FFF`
  (`~(a&b&c&d)`, que com as 4 iguais é um inversor). Hipótese: se os 4 pinos estão sempre em uso, trocar quem é quem não muda o
  conjunto de arcos e o atraso deixa de depender da permutação. **Não validada no Quartus**: o Fitter pode simplificar entradas
  iguais (o relatório de caminho mostra isso: se os pinos usados continuarem sendo 1 por estágio, a hipótese caiu). O atraso
  absoluto muda (STA considera o pior dos 4 arcos), então o `.sof` não é comparável em valor com os anteriores.
- **C (seed)** — o Fitter recomeça do zero; testa se a trava de posição resiste.
- **D (lock off)** — quanto a trava ajuda de fato.

## Como ler a saída
- "POSIÇÃO das 50 LUTs idêntica": a trava funcionou.
- "De onde vem a diferença": `posição` > 0 = a trava falhou; `pino` > 0 = permutação de pino (o caso medido); `só rota` > 0 = IC diferente com mesmo pino (o que o Lite não trava).
- "DISPERSÃO ... ps" contra 24,0 ps (passo/4).

## Opções se a dispersão continuar alta (decisão: opção 1, política, adotada em 09/12/2026)
1. **Política**: um `.sof` por campanha + leitura de referência no início (não reduz a dispersão; a torna irrelevante para o envelhecimento).
2. **Variante B** se a hipótese do pino se confirmar.
3. **Cadeia de carry (M1)**: a ligação entre estágios é fixa no silício, sem escolha de pino. Pacote `CARRY_arquivos.zip` guardado, não aplicado.

## Política adotada (09/12/2026): um `.sof` por campanha
Decisão: toda campanha de medição (variação de temperatura, tensão, envelhecimento) usa **um único `.sof`**, gravado uma vez e sem
recompilar durante a campanha; o primeiro trecho de cada campanha é a **leitura de referência** (baseline) com o `.sof` em condição nominal.
Comparações entre campanhas só valem em variação relativa à referência da própria campanha, nunca em valor absoluto entre `.sof` diferentes.
Evidência: o mesmo `.sof` reprogramado 4 vezes deu 1840,17 / 1840,18 / 1840,18 / 1840,18 passos (dispersão de 1 ps); a posição das 50 LUTs é
idêntica em todas as compilações. A dispersão entre **recompilações** (7597 ps; 631 ps com `PIN_MODE=1`) é uma propriedade conhecida do
Fitter do Quartus Lite e fica **contornada pela política**: como nenhuma campanha recompila, ela não entra nos resultados. Nenhuma
redução adicional é necessária; `PIN_MODE=1` e a cadeia de carry (acima) ficam como alternativas registradas, não adotadas.
