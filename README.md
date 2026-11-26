# Reconciliação de pedidos — origem x destino

Case técnico de Engenharia de Dados. A partir de um log de eventos de pedidos (origem), o script reconstrói o estado atual de cada pedido, compara com a tabela analítica (destino) e classifica as divergências.

## Como rodar

Requer Python 3.9+ e nenhuma biblioteca externa.

```
python reconciliar.py
```

## Arquivos

| Arquivo | O que é |
|---|---|
| `reconciliar.py` | Lê os dois CSVs, reconstrói o estado atual de cada pedido a partir do log, compara com o destino e gera as saídas |
| `relatorio_divergencias.csv` | Uma linha por divergência: `id_pedido`, `tipo_divergencia`, `campo`, `valor_origem`, `valor_destino`, `observacao` |
| `estado_reconstruido.csv` | O estado atual de cada pedido segundo o log (útil para auditar a reconstrução) |
| `RESUMO.md` | Resultado para a gerência comercial |
| `DECISOES.md` | Decisões, casos ambíguos, premissas, limitações e uso de IA |
| `pedidos_origem.csv`, `pedidos_destino.csv` | Dados recebidos |
