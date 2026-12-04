# Kairos Bar 1.7.0 Beta 1

Esta é a primeira beta pública da linha 1.7.0 do Kairos Bar para Linux.
Destina-se a testes e recolha de feedback; ainda não representa uma versão
estável nem uma declaração de compatibilidade gráfica completa.

## Novidades e correções

- Compatibilidade Linux: ajustes no gestor de janelas, deteção dos backends e
  integração com as sessões X11/Wayland, mantendo explícitos os limites impostos
  pelo compositor GNOME/Mutter em Wayland.
- Interface: refinamentos do tema GTK, estados hover/active, foco, botões e
  apresentação dos popovers, com maior consistência entre ambientes Linux.
- Conversores: melhorias de foco e interação; conversão de SVG através de
  GdkPixbuf/librsvg e suporte adicional ao formato ICO.
- Área de transferência: refinamentos no estado hover das entradas e dos seus
  controlos.
- Notas, Bíblia e módulos: ajustes de apresentação e comportamento nos
  popovers e nas secções da aplicação.
- Empacotamento: ícones PNG em múltiplas resoluções, dependências declaradas
  para os conversores de imagem e pacotes separados para Ubuntu Noble e Debian
  Trixie.

## Pacotes Linux

- `kairos-bar_1.7.0~beta1-1_all-noble.deb` — Ubuntu 24.04, Zorin OS 18 e Linux Mint 22.x
  (Noble).
- `kairos-bar_1.7.0~beta1-1_all-trixie.deb` — Debian 13 / Parrot OS 7 (Trixie; inclui a
  dependência GTK4 Layer Shell).

## Validação

A suíte completa executou **203 testes, todos aprovados** (`unittest`). Os
metadados e o conteúdo instalável dos dois DEBs foram inspecionados, e os hashes
SHA-256 acompanham os artefactos desta entrega. A construção dos pacotes não equivale a validação gráfica em
todos os ambientes; em particular, o comportamento de posicionamento da dock
em GNOME Wayland continua sujeito às limitações do compositor e à validação
numa sessão real.
