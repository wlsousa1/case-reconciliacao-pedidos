# Resumo — por que o relatório de pedidos não bate com o sistema

**Para:** Gerência Comercial  **Base analisada:** 150 pedidos registrados no sistema (133 ativos hoje e 17 excluídos)

## O tamanho do problema

- **27 dos 150 pedidos (18%) estão errados no relatório** em algo que importa: o pedido falta, sobra, tem o status errado, o valor errado ou o cliente errado.
- Outros **4 pedidos** têm os números certos e só a data da última atualização errada. Não mexem no faturamento.
- Em **3 pedidos** o próprio sistema registrou duas informações diferentes no mesmo instante, e não dá para afirmar qual é a correta. Não os contei como erro (detalhes abaixo).

## Quanto isso custa

Considerando faturamento como a soma dos pedidos **pagos, enviados ou entregues**:

| | Valor |
|---|---|
| Faturamento real (sistema) | **R$ 189.565,02** |
| Faturamento no relatório | **R$ 179.049,38** |
| **Diferença** | **R$ 10.515,64 a menos no relatório (−5,5%)** |

O erro líquido esconde um erro maior: o relatório **deixa de contar R$ 20,7 mil** e **conta R$ 10,2 mil que não deveria**. Como um erro compensa o outro em parte, o total pode parecer "quase certo" em um mês e estar muito errado no outro.

## Os tipos de problema

| Problema | Pedidos | Efeito no faturamento do relatório |
|---|---|---|
| Pedido que existe no sistema e **não aparece** no relatório | 5 | −R$ 11.173,64 |
| Pedido **excluído** no sistema que **continua** no relatório | 5 | +R$ 8.431,96 |
| Relatório mostra uma **versão antiga** do pedido (status ou valor de antes) | 6 | −R$ 1.937,93 (−3.674,19 e +1.736,26) |
| Pedido com **valor zerado** no relatório (o valor real existe) | 3 | −R$ 5.836,01 |
| Pedido com **cliente errado** | 3 | sem efeito no total, mas a venda vai para o cliente errado |
| Pedido **repetido** no relatório | 4 | sem efeito hoje; dobra a contagem de pedidos |
| Valor diferente em 3 centavos | 1 | −R$ 0,03 |

**Os 3 casos sem resposta certa.** Nos pedidos 10054, 10105 e 10149 o sistema gravou duas mudanças no mesmo minuto, com valores diferentes. Dependendo de qual vale, o faturamento real fica entre R$ 188.771,59 e R$ 192.943,82. Precisamos que o time do sistema diga qual das duas é a definitiva.

**Um risco a confirmar.** No relatório, 18 pedidos têm o status escrito de outro jeito ("pago", " PAGO"). Se o relatório filtrar pelo texto exato, ele perde mais R$ 30,0 mil e a diferença sobe para R$ 40,5 mil.

## O que eu resolveria primeiro

**As atualizações que o processo de carga está perdendo.** Pedidos que não chegaram, exclusões que não foram aplicadas e pedidos parados numa versão antiga têm a mesma causa: o processo que alimenta o relatório não aplica todas as mudanças registradas no sistema. São **16 dos 27 pedidos errados** e **R$ 25,0 mil** de erro bruto, e o problema cresce a cada dia que passa. Corrigindo a carga para sempre recalcular o estado do pedido a partir do histórico completo, esses três problemas somem juntos.

Em paralelo, a correção do **valor zerado** é simples e rápida (uma regra na carga) e recupera R$ 5,8 mil.

A lista completa, pedido a pedido, está em `relatorio_divergencias.csv`.
