# Matriz de compatibilidade e validação — Fase G

**Data da validação dos pacotes:** 28 de novembro de 2026\
**Atualização dos registos:** 1 de dezembro de 2026\
**Resultado geral:** **PARCIAL — a instalação e a validação gráfica continuam pendentes**

A revisão Debian `0.1.0-1` é preservada como artefacto de validação anterior à
retificação de titularidade. A revisão `0.1.0-2` regista a titularidade
declarada e é a candidata oficial desta retificação; a classificação continua
condicionada aos testes de instalação e dos compositores abaixo.

A revisão `0.1.0-3` é um candidato de teste desta etapa de empacotamento, não
uma versão oficial. A construção e a inspeção estática não comprovam instalação
nem funcionamento gráfico; os caminhos e hashes do candidato ficam registados
no relatório de entrega desta etapa.

Os pacotes abaixo foram produzidos como DEBs binários `Architecture: all` com
`dpkg-deb`. O conteúdo foi extraído sob `/tmp` e testado sem instalar o pacote
no sistema. Os testes executados num DEB extraído não equivalem a instalação,
atualização, remoção ou validação do Dock num sistema alvo.

## Distribuições

| Distribuição | Alvo DEB | O que foi efetivamente validado | Estado |
|---|---|---|---|
| Zorin OS 18.1 | Ubuntu Noble 24.04 | É a máquina desta validação. Foram inspecionados o DEB Noble, os recursos e o Desktop Entry; os 156 testes passaram a partir do pacote extraído. Cinco testes que precisam de display foram ignorados. Não foi feita instalação dpkg/APT nem iniciado o Dock. | **PARCIAL** |
| Ubuntu 24.04 | Ubuntu Noble 24.04 | O pacote Noble foi construído e testado extraído na máquina Zorin/Noble; não foi usada uma instalação limpa de Ubuntu. | **PARCIAL** |
| Linux Mint 22.x | Ubuntu Noble 24.04 | Compatibilidade do alvo baseada na relação de base Noble; nenhuma máquina Mint foi usada. | **BLOQUEADO** |
| Parrot OS 7 | Debian Trixie 13 | O DEB Trixie foi construído e testado extraído no host Noble, com Python/GTK do host. Não foi usado Debian Trixie, Parrot, Python 3.13, GTK 4.18 ou KDE Wayland. | **BLOQUEADO** |

## Testes da árvore-fonte

Em 1 de dezembro de 2026, a suite da árvore-fonte foi executada com o Python do
`.venv`, usando diretórios XDG temporários. Foram executados 198 testes: 0
falhas e 10 ignorados. O teste de integração TXT→PDF foi explicitamente
ignorado por estar fora do âmbito desta etapa; os testes que requerem um display
GDK ativo também não validam a interface gráfica real. Este resultado não é um
teste dos DEBs instalados nem altera os resultados históricos dos pacotes
extraídos abaixo.

## Cenários gráficos e integrações

| Cenário | Estado | Evidência / limite |
|---|---|---|
| X11 com EWMH | **BLOQUEADO** | Nenhum Dock foi iniciado nem testado numa sessão X11 real. |
| GNOME Wayland com XWayland | **BLOQUEADO** | A sessão do host é Wayland, mas não foi iniciada uma segunda instância gráfica; o caminho XWayland do Dock não foi validado. |
| KDE Plasma Wayland com GTK4 Layer Shell | **BLOQUEADO** | Não havia uma sessão KDE/Trixie disponível para teste. A dependência Layer Shell aparece apenas no controlo do DEB Trixie; isso não comprova o protocolo no compositor. |
| MPRIS, notificações e D-Bus reais | **PARCIAL** | A suite cobre resiliência com serviços falsos/mocks; não foi feita integração com um leitor, daemon de notificações ou sessão D-Bus limpa. |
| Desktop Entry | **PARCIAL** | `desktop-file-validate` passou; `Gio.DesktopAppInfo` encontrou o ID e o executável quando o DEB estava extraído e os caminhos temporários estavam no ambiente. Não foi validada a atualização do menu após instalação real. |

## Empacotamento

| Verificação | Resultado |
|---|---|
| DEB Noble e DEB Trixie construídos | **APROVADO** pelo `dpkg-deb` disponível no host Noble; staging descartável em `/tmp`. Isto não foi um build dentro de imagens isoladas Noble e Trixie. |
| `dpkg-deb --info` e metadados | **APROVADO**; ambos declaram arquitetura `all`, Maintainer fornecido e dependências por alvo. O Trixie inclui `gir1.2-gtk4layershell-1.0`. |
| Conteúdo | **APROVADO**; launcher, Desktop Entry, SVG do aplicativo, módulos, CSS, SQLite e documentos legais presentes; caches e testes internos ausentes. |
| Recursos fora do checkout | **APROVADO** nos testes de extração; importação, CSS e base Almeida resolveram dentro do diretório extraído do DEB. |
| Suite por pacote extraído | **APROVADO no host**; 156 testes passaram em cada extração, com 5 testes de interação que precisam de display ignorados. Os testes para Trixie ainda usaram as bibliotecas Noble do host. |
| Instalação, atualização e remoção dpkg/APT | **BLOQUEADO**; não foi possível validar sem privilégios de instalação. A extração e remoção do diretório temporário não substituem o ciclo real do gestor de pacotes. |
| `lintian` e build fonte Debian | **BLOQUEADO**; `lintian`, `dpkg-buildpackage` e `debhelper` não estavam disponíveis. Os artefactos são DEBs binários produzidos diretamente, não um pacote fonte Debian completo. |

## Artefactos

Os artefactos de validação `0.1.0-1` e os candidatos `0.1.0-2`, com os
respetivos SHA-256, permanecem localmente em `dist/deb/`, organizados por base
em `noble/` e `trixie/`. Os pacotes `0.1.0-1` devem ser preservados como
validação, não distribuídos como versão oficial retificada. `/dist/` está agora
excluído pelo `.gitignore`; os artefactos não foram instalados nem validados
nesta etapa.

Os DEBs `0.1.0-3` são candidatos separados para Noble e Trixie. O ficheiro
`dist/deb/SHA256SUMS` existente conserva os hashes anteriores; os hashes novos
são apresentados no relatório desta etapa sem substituir esse ficheiro.

## Pendências para declarar distribuição validada

1. Instalar, atualizar e remover os DEBs em ambientes de teste descartáveis com
   Ubuntu Noble e Debian Trixie; verificar que os dados XDG do utilizador
   sobrevivem à remoção.
2. Repetir a instalação e os testes em Ubuntu, Zorin, Mint e Parrot reais ou em
   ambientes representativos isolados.
3. Testar X11/EWMH, GNOME Wayland/XWayland e KDE Plasma Wayland/Layer Shell sem
   iniciar um segundo compositor.
4. Validar o arranque, o Dock, MPRIS, notificações e o worker neural com as
   dependências nativas de cada base.
5. Executar `lintian` e, se for necessária a publicação de fontes Debian,
   preparar e testar um pacote fonte em builders Noble e Trixie.

Até essas verificações serem feitas, os artefactos são **pacotes de validação**,
não uma declaração de compatibilidade oficial completa.
