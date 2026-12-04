# Instalação Linux do Kairos Bar

## Pacotes suportados

- **Ubuntu Noble 24.04**: Ubuntu 24.04, Zorin OS 18 e Linux Mint 22.x.
- **Debian Trixie 13**: Parrot OS 7.

Os pacotes usam o mesmo código Python. O pacote Trixie declara GTK4 Layer Shell
para o Dock Wayland usado por padrão no Parrot 7.

## Arranque automático

Os pacotes DEB registam o Kairos Bar no autostart XDG da sessão do utilizador.
Depois da instalação, a Dock inicia automaticamente no próximo início de sessão.
O processo de instalação não lança uma aplicação gráfica como root. Para a
sessão que já está aberta, inicie `kairos-bar` uma vez pelo menu Aplicações ou
terminale; o identificador único da aplicação evita criar uma segunda Dock.

Para desativar o arranque automático apenas para o seu utilizador, crie
`~/.config/autostart/kairos-bar.desktop` com:

```ini
[Desktop Entry]
Type=Application
Hidden=true
```

**Responsável do projeto e titular declarado do código original:** Avelino
Cuenhe Télica. **Maintainer dos pacotes:** Avelino Cuenhe Télica
<eulinoficial@gmail.com>. O módulo neural Pestinha é componente de terceiros e
tem uma nota de proveniência separada; o respetivo titular individual não foi
confirmado.

Consulte [a matriz de compatibilidade e validação](compatibility-matrix.md)
para saber o que foi efetivamente verificado em cada ambiente.

## Instalar

Descarregue o DEB correspondente à base da distribuição: o ficheiro com
`noble` destina-se a Ubuntu/Zorin/Mint; o ficheiro com `trixie` destina-se a
Debian/Parrot. Instale-o com o gestor de pacotes do sistema. Por exemplo:

```bash
sudo apt install ./kairos-bar_1.7.0~beta1-1_all-noble.deb
```

APT instala as dependências declaradas no pacote a partir dos repositórios da
distribuição. Não instale NumPy, GTK ou PyGObject com `pip` no Python do sistema.

## Remover

```bash
sudo apt remove kairos-bar
```

`remove` desinstala os ficheiros do pacote e preserva as preferências, dados e
cache sob os diretórios XDG do utilizador. Não use `purge` se quiser manter
esses dados.

Os comandos acima são instruções para o utilizador. A instalação e remoção
reais por APT/dpkg ainda não foram testadas nesta fase; os DEBs foram extraídos
em diretórios temporários para inspeção e testes, sem alterar o sistema.

## Integrações opcionais

- FFmpeg, GStreamer e os respetivos codecs: conversão de vídeo.
- LibreOffice: conversões de documentos.
- `poppler-utils`: extração de texto de PDF.
- Pillow (`python3-pil`): conversão de imagens.
- `x11-utils`: sugestões de contexto que usam `xprop` em X11.
- Portal XDG, servidor de notificações e leitores MPRIS: integrações do ambiente
  e dos programas em execução.

A ausência destas integrações limita a função correspondente, mas não deve
impedir o arranque.

## Limitações conhecidas

- X11 exige um gestor de janelas que anuncie os átomos EWMH necessários.
- GTK4 Layer Shell não é suportado pelo GNOME/Mutter em Wayland. No Noble, o
  projeto tenta usar a sessão XWayland existente no GNOME quando disponível;
  o comportamento de reserva de espaço precisa de validação gráfica em Zorin.
- Parrot 7/KDE Wayland precisa do GTK4 Layer Shell instalado e do protocolo
  suportado pelo compositor.
- A construção dos dois arquivos DEB não comprova suporte em todas as sessões.
  Consulte a matriz de validação entregue com cada versão; cenários não testados
  devem permanecer identificados como não validados.
