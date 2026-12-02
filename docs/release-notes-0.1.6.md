# Kairos Bar 0.1.6

## Correções

- Pesquisa Rápida: Enter abre a consulta no navegador predefinido, sem API nem chave externa.
- Conversores: os campos da calculadora, unidades e cores recebem foco corretamente em X11.
- Kairos Flow: Notas passa a estar disponível como módulo selecionável nos perfis.
- Barra: ícones decorativos deixam de interceptar o ponteiro, evitando oscilações rápidas do estado hover nos botões.
- Área de transferência: o popover é reutilizado entre aberturas e a atualização do histórico começa depois de a interface ser apresentada; o carregamento das entradas continua em lotes.

## Pacotes Linux

- `kairos-bar_0.1.6-1_all.deb` — Ubuntu 24.04, Zorin OS 18 e Linux Mint 22.x (Noble).
- `kairos-bar_0.1.6-1_all.deb` — Debian 13 / Parrot OS 7 (Trixie; inclui a dependência GTK4 Layer Shell).

## Validação

- 200 testes automatizados passaram.
- Compilação dos módulos Python e `git diff --check` passaram.
- Os dois pacotes foram inspecionados com `dpkg-deb`; versão, arquitetura, dependências e ficheiros principais foram confirmados.

A validação automatizada não substitui os testes gráficos em cada ambiente/compositor. Consulte a matriz de compatibilidade do projeto para os limites de validação.
