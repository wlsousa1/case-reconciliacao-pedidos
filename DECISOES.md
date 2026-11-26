# Decisões, ambiguidades e limitações

## Como a solução funciona (em uma frase por etapa)

1. **Leitura e limpeza da origem:** descarto eventos repetidos idênticos (a fila entrega mais de uma vez) e converto o horário para UTC.
2. **Reconstrução:** para cada pedido, ordeno os eventos pelo `atualizado_em` (não pela ordem do arquivo) e aplico um por um: `I` cria, `U` atualiza, `D` exclui. O estado depois do último evento é o "estado atual real".
3. **Comparação:** cruzo esse estado com o destino, campo a campo, e classifico cada diferença pela **causa provável**, não só pelo campo.
4. **Impacto:** somo o faturamento dos dois lados e atribuo a diferença de cada pedido ao seu tipo de divergência.

Tudo está em `reconciliar.py` (só biblioteca padrão do Python). Ele gera `relatorio_divergencias.csv` e `estado_reconstruido.csv` e imprime os números do `RESUMO.md`.

---

## 1. Decisões tomadas

### 1.1 O destino grava horário em UTC; a origem grava em horário de Brasília (−03:00)
**Evidência:** nas linhas em que status, valor e cliente batem, o horário do destino é exatamente **3 horas depois** do horário local da origem em 110 casos. As 4 exceções são justamente as datas divergentes (seção 2.7). O script imprime essa checagem a cada execução.
**Decisão:** converto a origem para UTC antes de comparar. **Descartado:** comparar o texto das datas, o que marcaria quase todos os pedidos como divergentes (falso positivo em massa).

### 1.2 Status escrito de outro jeito não é divergência
O destino tem 18 linhas com espaços ou minúsculas (`" PAGO"`, `"pago"`, `"ENVIADO "`). Normalizo os dois lados com `strip().upper()`. O dado de negócio é o mesmo, então **não reporto** como divergência. Aponto como **risco** no RESUMO: se o relatório filtrar pelo texto exato, perde R$ 30,0 mil.

### 1.3 Ordem cronológica, não ordem de chegada
O enunciado diz que o arquivo está na ordem em que os eventos chegaram pela fila. Ordeno por `atualizado_em`. A ordenação é estável, mas a ordem do arquivo **não é usada como critério de desempate** (seção 2.1).

### 1.4 Eventos duplicados
5 linhas são cópias exatas de outra (todas as colunas iguais): descartadas. Linhas parecidas com horário diferente (ex.: 10057 com dois `ENVIADO` em dias diferentes) **não** são duplicadas: são eventos distintos que repetem o mesmo estado, e são inofensivas para o estado final.

### 1.5 Vale o último evento; não imponho uma "máquina de estados"
No log, **30 pedidos voltam de status** (ex.: `ENTREGUE` → `ENVIADO`) e **35 saem de `CANCELADO`** para outro status. Se eu impusesse um fluxo `NOVO → PAGO → ENVIADO → ENTREGUE`, estaria inventando regra de negócio que ninguém me deu e contradizendo o log em quase metade dos pedidos. **Decisão:** a origem é a fonte da verdade, então vale o último evento. Essas transições estranhas são um problema de qualidade **da origem**, não uma divergência entre origem e destino.

### 1.6 Valor vazio significa "o valor não mudou"
3 eventos `U` vêm com `valor_total` vazio (10064, 10098, 10119). Nos três, o evento só muda o status, e o pedido já tinha valor nos eventos anteriores. **Decisão:** mantenho o último valor conhecido, como num CDC que manda só o que mudou. O destino gravou `0,00` → tipo `VALOR_NULO_GRAVADO_COMO_ZERO`. **Alternativa descartada:** vazio = zero, o que tornaria o destino correto. Descartei porque nenhum outro pedido do log tem valor zero, e um pedido `PAGO` de R$ 0,00 não faz sentido comercial.

### 1.7 Tolerância de R$ 0,01 para valores
Três pedidos diferem em exatamente 1 centavo (10031, 10045, 10141), o que é típico de arredondamento entre sistemas diferentes. **Não reporto.** O pedido 10020 difere em 3 centavos (2.448,01 x 2.447,98) e o valor do destino não aparece em nenhum evento do log: **reporto** como `VALOR_DIVERGENTE`. A tolerância é a constante `TOLERANCIA_VALOR` no topo do script.

### 1.8 A classificação é pela causa, não pelo campo
O mesmo sintoma ("status diferente") pode ter causas e correções diferentes. Uso a causa porque é ela que diz o que consertar:

| Tipo | Regra | Pedidos |
|---|---|---|
| `AUSENTE_NO_DESTINO` | ativo na origem, não está no destino | 5 |
| `EXCLUIDO_NA_ORIGEM_PRESENTE_NO_DESTINO` | último evento é `D`, mas está no destino | 5 |
| `DESTINO_DESATUALIZADO` | o destino é idêntico (status, valor, cliente **e horário**) a um evento **anterior** do log | 6 |
| `VALOR_NULO_GRAVADO_COMO_ZERO` | o último evento veio sem valor e o destino gravou 0,00 | 3 |
| `VALOR_DIVERGENTE` | valor diferente que não corresponde a nenhum evento | 1 |
| `STATUS_DIVERGENTE` | status diferente que não corresponde a nenhum evento | 0 |
| `CLIENTE_DIVERGENTE` | `id_cliente` diferente | 3 |
| `DUPLICADO_NO_DESTINO` | o mesmo `id_pedido` em mais de uma linha | 4 |
| `DATA_ATUALIZACAO_DIVERGENTE` | dados certos, só a data difere (baixa gravidade) | 4 |
| `INCONCLUSIVO_EMPATE_NA_ORIGEM` | não dá para saber o estado real (seção 2.1) | 3 |

`STATUS_DIVERGENTE` ficou com zero casos: toda diferença de status encontrada é explicada por um destino desatualizado. Mantive o tipo para a regra continuar valendo em cargas futuras.

### 1.9 Uma linha por campo divergente
Um pedido pode ter mais de uma linha no relatório (ex.: 10050 tem status **e** valor desatualizados). No RESUMO, conto **pedidos**, não linhas, para não inflar os números. Os 27 pedidos não se repetem entre os tipos.

### 1.10 Duplicados no destino não geram divergência dobrada
Quando o destino tem duas linhas para o mesmo pedido, reporto uma vez `DUPLICADO_NO_DESTINO` e comparo os campos com **a linha mais parecida** com a origem. Nos 4 casos, uma das linhas está correta, então não há divergência extra.

### 1.11 Definição de faturamento
O enunciado não define. Uso a **soma de `valor_total` dos pedidos `PAGO`, `ENVIADO` ou `ENTREGUE`** (dinheiro que entrou). `NOVO` ainda não foi pago e `CANCELADO` não fatura. No destino, somo **todas as linhas**, como um relatório faria, inclusive as duplicadas e com o status já normalizado. A constante `STATUS_FATURADOS` muda essa definição.

---

## 2. Casos sem resposta única

### 2.1 Dois eventos diferentes no mesmo instante (10054, 10105, 10149)
| Pedido | Candidato A | Candidato B | Destino |
|---|---|---|---|
| 10054 | PAGO 4.096,05 | ENVIADO 3.792,64 | PAGO 4.096,05 |
| 10105 | ENVIADO 6.615,23 | PAGO 6.125,21 | ENVIADO 6.615,23 |
| 10149 | PAGO 3.378,80 | CANCELADO 3.649,10 | CANCELADO 3.649,10 |

Os dois eventos têm o mesmo `atualizado_em`, até o minuto. Avaliei três critérios de desempate:
- **Ordem do arquivo:** é a ordem de chegada da fila, que o enunciado diz não ser confiável.
- **Progressão de status:** escolheria `ENVIADO` em 10054 (o destino diz `PAGO`), e não tem resposta para `PAGO` x `CANCELADO` em 10149.
- **Maior/menor valor:** arbitrário.

Qualquer escolha seria um chute apresentado como certeza. **Decisão:** classifico como `INCONCLUSIVO`. Como o destino bate com um dos candidatos nos três casos, **não conto como erro**. No faturamento real adoto o candidato do destino e informo a faixa possível: **R$ 188.771,59 a R$ 192.943,82**. **O que resolveria:** um número de sequência no evento (LSN/offset), que peço ao time da origem.

### 2.2 Valor vazio
Ver 1.6. Se o time da origem disser que vazio significa zero, esses 3 pedidos saem do relatório e o faturamento real cai R$ 5.836,01.

### 2.3 Pedido excluído e recriado com o mesmo id (10011, 10029, 10126)
Os três têm `I → … → D → I → U`. É reaproveitamento de id? Ou um "desfazer exclusão"? **Decisão:** vale o último ciclo, e o pedido existe com os dados do novo `I`. Para o **estado atual** as duas leituras dão o mesmo resultado (o destino concorda nos três). Para métricas históricas, como "pedidos criados no mês", a diferença importaria.

### 2.4 Transições "impossíveis"
Ver 1.5. Ex.: 10093 vai `NOVO → CANCELADO → PAGO → ENTREGUE`. Considero `ENTREGUE` o estado atual, e o destino (`PAGO`) está desatualizado. Quem defende uma máquina de estados chegaria a outro número, e eu levaria essa conversa ao time da origem, não resolveria no relatório.

### 2.5 Pedidos excluídos que estavam cancelados (10010, 10056)
No destino aparecem como `CANCELADO`. Seria o destino representando exclusão como cancelamento? **Não:** o horário do destino é o do evento de cancelamento, e não o da exclusão, então ele simplesmente não aplicou o `D`. Reporto como divergência, **sem impacto financeiro**.

### 2.6 Diferenças de centavos
Ver 1.7. Quem usar tolerância zero terá 3 divergências a mais. Quem usar tolerância de R$ 0,05 terá uma a menos (10020).

### 2.7 Data de atualização divergente com dados corretos (10023, 10053, 10060, 10129)
Em 10053, 10060 e 10129, a data do destino tem **a mesma hora e minuto** do último evento, mas outro **dia**, e não corresponde a nenhum evento do log. Parece corrupção do campo de data na carga. Em 10023, o destino guarda a data de um evento anterior com os mesmos valores (o último evento não mudou nada). Reporto num tipo de **baixa gravidade**, separado da contagem principal. É defensável não reportar, já que a área comercial não usa essa coluna para faturar.

### 2.8 Captura iniciada depois do início da operação
4 pedidos não têm `I` (10013, 10059, 10081, 10103). Como cada `U` traz a linha completa, reconstruo o estado mesmo assim, e os quatro batem com o destino. **Ponto cego:** um pedido criado **antes** da captura e **nunca alterado** depois não aparece no log. Se ele estiver no destino, minha regra o marcaria como "sem origem". Nenhum caso assim apareceu, mas a regra precisaria ser revista com mais dados.

---

## 3. Premissas assumidas

- Cada evento traz a foto completa da linha (status, valor, cliente), exceto o valor quando vazio (1.6).
- A origem é a fonte da verdade. O destino é alimentado só por esse log.
- O "estado atual" é o estado depois do último evento do arquivo.
- O `id_cliente` pode mudar ao longo da vida do pedido. 4 pedidos trocam de cliente no próprio log (10004, 10027, 10114, 10128), e vale o último.
- O destino está em UTC (1.1).

## 4. Problemas que aponto nos dados e no enunciado

- **Não há número de sequência nos eventos.** Sem ele, os empates da seção 2.1 não têm solução.
- **O destino viola a própria regra** de "uma linha por pedido" (4 ids duplicados) e não padroniza o status.
- **Padrão nos clientes errados:** nos 3 casos, o cliente do destino é exatamente **o da origem + 23** (528→551, 510→533, 542→565). Isso não parece erro de digitação, e sim um bug de mapeamento de chave na carga. Vale investigar antes que atinja mais pedidos.
- **O enunciado não define faturamento** (1.11) nem diz se vazio é zero (1.6).
- O evento `D` traz status e valor, o que é inofensivo, mas mostra que a origem grava a foto da linha também na exclusão.

## 5. Limitações

- **Escala:** o script carrega tudo em memória com dicionários Python. Com 1000x o volume (~475 mil eventos) ainda roda em segundos. Com centenas de milhões, eu levaria a mesma lógica para SQL (DuckDB, ou o próprio warehouse): `ROW_NUMBER() OVER (PARTITION BY id_pedido ORDER BY atualizado_em DESC)` para o último evento, `LAST_VALUE(valor_total IGNORE NULLS)` para manter o valor, e `FULL OUTER JOIN` com o destino. Também processaria de forma incremental, só pedidos com eventos novos desde a última execução.
- **Não detecta eventos que o log perdeu.** Se a origem nunca registrou uma mudança, a reconciliação não tem como saber.
- **A classificação por causa é heurística.** `DESTINO_DESATUALIZADO` exige que o destino bata exatamente com um evento anterior. Um destino errado por outro motivo cai em `VALOR_DIVERGENTE` ou `STATUS_DIVERGENTE`, que são genéricos.
- **Tolerância e definição de faturamento são fixas** no código (constantes no topo do script). O ideal seria validar as duas com o negócio.
- Não há testes automatizados. Com mais tempo, criaria casos pequenos para cada regra: empate, valor vazio, exclusão e recriação, duplicado.

## 6. Uso de IA

- **Ferramenta:** Claude (Anthropic), usado pelo Claude Code.
- **Em quais partes:** na exploração inicial dos dados, na escrita do `reconciliar.py` e no rascunho deste documento e do `RESUMO.md`.
- **Para quê:** acelerar a varredura dos arquivos, a escrita do código e a redação. Revisei o código e os números, e as decisões dos casos ambíguos são minhas.
