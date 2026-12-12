# Kairos Bar 1.7.0 Beta 3

Esta atualização corrige a apresentação das capas de música recebidas através
do MPRIS, incluindo Spotify e outros leitores que publicam URLs HTTPS.

## Correções

- Corrigida a validação de hosts DNS usados nas capas de álbum. A validação
  anterior tratava nomes DNS como endereços IP inválidos e rejeitava todos os
  hosts com nome, impedindo o carregamento de capas remotas.
- Mantida a proteção contra destinos locais, privados e não globais, incluindo
  validação dos redirecionamentos HTTP.
- Adicionados testes de regressão para hosts públicos e privados.

## Pacotes

- `kairos-bar_1.7.0~beta3-1_all-noble.deb` — Ubuntu 24.04 / Zorin OS 18 (Noble).
- `kairos-bar_1.7.0~beta3-1_all-trixie.deb` — Debian 13 (Trixie).
