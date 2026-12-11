# Kairos Bar 1.7.0 Beta 2

A segunda beta pública da linha 1.7.0 para Linux. Esta versão reúne melhorias
do companheiro Kai, correções de comportamento e uma ronda significativa de
robustez, segurança e empacotamento.

## Novidades e correções

- **Kai:** expressões emocionais persistentes, reações a estímulos, inclinação
da cabeça durante o arrasto e os toques, animações mais suaves e olhos
vermelhos após dez dias sem leitura bíblica quando Holy Touch está ativo.
- **Leitura bíblica:** contabilização de leitura validada por períodos de três
minutos e atualização do estado emocional do Kai.
- **Conversores:** cancelamento de operações e filas mais fiável, encerramento
de processos externos, validação dos caminhos de saída e limites de cálculo.
- **Clipboard:** limites de tamanho e armazenamento, validação de caminhos,
permissões privadas e filtragem adicional de credenciais.
- **Configurações:** validação de tipos, gravação atómica e recuperação segura
de ficheiros JSON danificados.
- **Kairos Flow e artwork:** deteção de janelas mais precisa e validação de
destinos de rede.
- **Empacotamento:** exclusão de backups e temporários dos pacotes DEB,
permissões mais restritas e versões alinhadas nos metadados.
- **Testes:** novos testes de regressão para segurança, cancelamento, Clipboard,
calculadora, deteção de janelas e empacotamento.

## Pacotes

- `kairos-bar_1.7.0~beta2-1_all-noble.deb` — Ubuntu 24.04, Zorin OS 18 e Linux Mint 22.x.
- `kairos-bar_1.7.0~beta2-1_all-trixie.deb` — Debian 13 e derivados Trixie.

## Validação

A suíte completa executou **245 testes, todos aprovados**. A compilação Python
e git diff --check também passaram. Os pacotes DEB são construídos e
inspecionados separadamente para Noble e Trixie. A beta não representa uma
certificação de segurança nem validação gráfica em todos os compositores;
consulte a matriz de compatibilidade.
