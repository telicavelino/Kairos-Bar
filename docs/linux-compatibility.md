# Compatibilidade Linux e distribuição

Este documento descreve como Kairos-Bar identifica capacidades reais da sessão,
quais dependências pertencem ao sistema operativo e que comportamento esperar
quando um serviço opcional não existe. A presença de uma biblioteca nunca é
tratada como prova de que o compositor implementa o protocolo.

Os alvos oficiais de distribuição são Ubuntu Noble 24.04 (incluindo Zorin OS 18
e Linux Mint 22.x) e Debian Trixie 13 (Parrot OS 7). O estado observado nesta
fase está registado em [Matriz de compatibilidade](compatibility-matrix.md).

## O que a aplicação deteta

`PlatformCapabilities` relata separadamente:

- backend GDK ativo (`x11`, `wayland` ou `unknown`) e `XDG_SESSION_TYPE`;
- disponibilidade de X11 e suporte EWMH do gestor de janelas;
- presença da biblioteca GTK4 Layer Shell e suporte ao protocolo no compositor;
- acesso ao D-Bus de sessão;
- dono D-Bus de notificações e do portal XDG;
- presença da interface Screenshot e do método `PickColor` no portal;
- nomes de serviços MPRIS ativos.

Um valor `false` significa que a sondagem conseguiu confirmar ausência; `None`
significa que não foi possível concluir. A sondagem de serviços é assíncrona e
ocorre depois de a janela principal ser apresentada. Ela não muda o compositor,
instala serviços ou altera preferências.

O dock usa EWMH no backend X11 se o gestor anunciar os átomos necessários. No
backend Wayland usa GTK4 Layer Shell apenas quando a biblioteca e o compositor
aceitam o protocolo. Mutter/GNOME não implementa Layer Shell; neste caso, o
programa recusa abrir uma janela comum disfarçada de dock. Não inicia Picom ou
outro compositor secundário.

## Dependências e nomes dos pacotes

Os nomes variam entre bases e versões. Os exemplos abaixo são nomes publicados
nos repositórios oficiais; confirme a suite da instalação antes de instalar.

| Família | GTK 4 e introspecção | Cairo/Python | NumPy | Layer Shell GTK4 (opcional) |
|---|---|---|---|---|
| Ubuntu 24.04, Zorin baseado nela, Linux Mint baseado nela | `gir1.2-gtk-4.0`, `python3-gi` | `python3-cairo`, `python3-gi-cairo` | `python3-numpy` | `gir1.2-gtk4layershell-1.0` apenas se existir na suite |
| Debian, Parrot baseado nela | `gir1.2-gtk-4.0`, `python3-gi` | `python3-cairo`, `python3-gi-cairo` | `python3-numpy` | `gir1.2-gtk4layershell-1.0` nas suites que o publicam |
| Fedora | `gtk4`, `python3-gobject` | `python3-cairo` | `python3-numpy` | `gtk4-layer-shell` |
| Arch Linux | `gtk4`, `python-gobject` | `python-cairo` | `python-numpy` | `gtk4-layer-shell` |

Referências aos pacotes: [Ubuntu GTK4 GIR](https://packages.ubuntu.com/noble/gir1.2-gtk-4.0), [Ubuntu PyGObject](https://packages.ubuntu.com/noble/python3-gi), [Ubuntu PyCairo/PyGObject Cairo](https://packages.ubuntu.com/noble/python3-gi-cairo), [Ubuntu NumPy](https://packages.ubuntu.com/noble/python3-numpy), [Debian PyGObject](https://packages.debian.org/bookworm/python/python3-gi), [Debian Cairo bindings](https://packages.debian.org/bookworm/python/python3-gi-cairo), [Debian GTK4 Layer Shell GIR](https://packages.debian.org/trixie/introspection/gir1.2-gtk4layershell-1.0), [Fedora GTK4](https://packages.fedoraproject.org/pkgs/gtk4/gtk4/), [Fedora PyGObject](https://packages.fedoraproject.org/pkgs/pygobject3/python3-gobject/), [Fedora PyCairo](https://packages.fedoraproject.org/pkgs/pycairo/python3-cairo/), [Fedora NumPy](https://packages.fedoraproject.org/pkgs/numpy/python3-numpy/), [Fedora GTK4 Layer Shell](https://packages.fedoraproject.org/pkgs/gtk4-layer-shell/gtk4-layer-shell/), [Arch PyGObject](https://archlinux.org/packages/extra/x86_64/python-gobject/), [Arch PyCairo](https://archlinux.org/packages/extra/x86_64/python-cairo/), [Arch NumPy](https://archlinux.org/packages/extra/x86_64/python-numpy/), [Arch GTK4 Layer Shell](https://archlinux.org/packages/extra/x86_64/gtk4-layer-shell/).

Zorin e Mint acompanham a base Ubuntu indicada pela sua versão; Parrot acompanha
a base Debian que a distribuição declara. Estes nomes não garantem que cada
versão antiga tenha GTK4 ou Layer Shell nos repositórios ativados. O pacote
Layer Shell é opcional: sem ele, GTK, módulos não relacionados e sessões X11
compatíveis continuam a funcionar.

Também são opcionais e detetados na hora de usar cada função:

- LibreOffice para conversões de documentos;
- FFmpeg ou codecs GStreamer para conversões de vídeo;
- `pdftotext` para extrair texto de PDFs;
- portal XDG com `Screenshot.PickColor` para escolher um pixel do ecrã;
- servidor `org.freedesktop.Notifications` para notificações desktop;
- players que anunciam MPRIS para controlos de música.

Ausência de qualquer item opcional deve produzir estado indisponível e uma
mensagem útil, sem impedir o arranque. O Pipette não simula captura se o portal
não oferece `PickColor`.

## Formas de executar e distribuir

| Opção | Integração GTK/desktop | NumPy | Estado para este projeto |
|---|---|---|---|
| Python do sistema e pacotes da distribuição | Mais direta: PyGObject, GTK, Cairo, typelibs e plugins combinam com as bibliotecas nativas | pacote nativo `python3-numpy`/equivalente, ou distribuição do aplicativo | Caminho recomendado para Zorin, Mint e Parrot |
| Virtualenv Python | Um venv isolado comum não inclui PyGObject/GTK; precisa partilhar os bindings do sistema ou receber as dependências nativas corretamente | `numpy>=1.24` pode ser instalado no venv | Útil no desenvolvimento; não executar `pip` contra o Python do sistema |
| Flatpak | Isola SDK, runtimes, serviços e acesso ao desktop; exige manifesto, permissões e testes próprios | precisa estar incluído no runtime/app | Não implementado nem exigido nesta versão |

O `pyproject.toml` declara NumPy. CSS, ícones, respetivas atribuições/licenças e
a Bíblia SQLite são package-data dentro de `kairos_bar`; o runtime resolve-os
pela localização real do pacote com `importlib.resources`. O Desktop Entry é
tratado separadamente como integração de desktop. GTK/PyGObject/Cairo continuam
dependências nativas da plataforma, não uma tentativa de compilar GTK via pip.
A aplicação não contém um instalador que eleve privilégios ou execute o gestor
de pacotes.

## Caminhos de utilizador e recursos

Preferências, dados mutáveis e cache usam os diretórios XDG:

- configuração: `$XDG_CONFIG_HOME/kairos-bar`, por omissão `~/.config/kairos-bar`;
- dados: `$XDG_DATA_HOME/kairos-bar`, por omissão `~/.local/share/kairos-bar`;
- cache: `$XDG_CACHE_HOME/kairos-bar`, por omissão `~/.cache/kairos-bar`.

Valores XDG relativos são ignorados conforme a regra de caminho absoluto. Se o
utilizador já tinha os defaults antigos e define outro `XDG_*_HOME`, o conteúdo
é copiado apenas quando o destino ainda não existe. As origens são mantidas; a
aplicação não apaga nem substitui destinos existentes.

O destino padrão das conversões é obtido por GLib a partir do diretório
Documents configurado. Sem esse diretório, usa os dados XDG da aplicação.
Recursos de leitura (CSS, ícones e SQLite) são resolvidos primeiro dentro do
pacote Python, inclusive quando ele está num site-packages do utilizador. Os
caminhos antigos da árvore de desenvolvimento continuam acessíveis por
symlinks; a localização antiga `share/kairos-bar` é mantida como fallback para
instalações anteriores. O Desktop Entry é instalado separadamente em
`/usr/share/applications`, com o ícone em `hicolor/scalable/apps`; o GIO
reconheceu o ficheiro e o ID quando testado a partir da árvore extraída do DEB.
Uma instalação real do pacote no sistema ainda não foi executada.

A descoberta do setuptools inclui explicitamente `kairos_bar`, `core` e
`interface`, desativa namespace packages e exclui `kairos_bar/tests_fase3`.
Wheel/sdist foram tratados na Fase B. Nesta fase foram construídos DEBs binários
diretamente com `dpkg-deb`; isso não equivale a um build de pacote fonte com
`dpkg-buildpackage` nem a um build dentro de uma imagem Noble/Trixie. Consulte a
matriz para distinguir as verificações do arquivo e dos recursos dos testes de
instalação e compositor que permanecem pendentes.

## Testes e limites de validação

Executar a suite no interpretador que vê GTK4/PyGObject:

```bash
python3 -m unittest discover -s tests -v
```

O teste TXT→PDF usa LibreOffice. Na validação desta fase, a suite passou com
HOME/XDG temporários fora do sandbox; o sandbox bloqueou a criação de um D-Bus
privado e fez o LibreOffice terminar com erro silencioso. As sondagens D-Bus
foram testadas com serviços falsos. Um teste sem display não valida EWMH do
compositor nem Layer Shell na sessão gráfica real. A compatibilidade do Dock
precisa ser validada em cada compositor/sessão. Se a aplicação informa backend
Wayland e Layer Shell indisponível, não há fallback para uma janela comum.

Para conversões de documentos, cada chamada do LibreOffice usa um perfil
temporário isolado. A suite executada nesta fase confirmou TXT→PDF e as demais
conversões cobertas pelos testes. Isso não valida conversões em todas as
distribuições nem substitui os testes de instalação listados na matriz.
