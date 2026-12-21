# Kairos-Bar

> **Windows Synapse Alpha — 0.1.7a1**
> The Windows port is experimental and still requires real Windows 11 validation. It now includes the Qt dock/AppBar, DWM Acrylic with opaque fallback, Kai interaction and movement, drag-and-drop conversion, Bible (Almeida 1911 offline), Holy Touch scheduling, notes, reminders, persistent timer/Pomodoro, text/image/file clipboard history, global media keys, screen Color Picker, manual Kairos Flow profiles, startup registration and preferences. Known limitations: media metadata/artwork and automatic Windows context detection are not implemented; document/video conversion requires compatible external tools; multi-monitor/DPI behavior, Acrylic rendering, packaging and startup must be validated on Windows 11. **Beta de testes: podem existir falhas e funcionalidades incompletas.**

**Kairos Bar** é um projeto de dock de produtividade multiplataforma, construído em Python. A versão Linux usa GTK4 e a porta Windows usa Qt/PySide6. A versão Windows permanece Alpha; a versão Linux é distribuída como Beta. O código partilhado vive no pacote `kairos_bar`, incluindo o núcleo local do Kai.

## Windows Alpha (experimental)

A porta Windows usa Qt/PySide6 e a integração Win32/DWM. Consulte
[`docs/windows-stage5-dock-shell.md`](docs/windows-stage5-dock-shell.md) para
ver o estado real, requisitos, execução e limitações. O script
`tools/windows/build_alpha.ps1` prepara uma pasta executável em Windows 11;
não cria ainda um instalador certificado. A dependência gráfica usa o pacote
completo `PySide6` abaixo da versão 6.10, incluindo Qt WebEngine e WebChannel
para a apresentação de boas-vindas partilhada com o site.

## Requisitos

- Python 3.10 ou superior, GTK 4, PyGObject e bindings Cairo fornecidos pelo
  sistema operativo.
- NumPy 1.24 ou superior para o runtime neural.
- Uma sessão gráfica compatível com os protocolos de dock descritos em
  [`docs/linux-compatibility.md`](docs/linux-compatibility.md).

PyGObject/GTK devem vir dos pacotes do sistema, porque dependem das bibliotecas
nativas e dos typelibs presentes na distribuição. NumPy pode vir do pacote
Python da distribuição ou do ambiente isolado da aplicação.

## Ambiente Python e execução

O runtime neural requer `numpy>=1.24`. No desenvolvimento, um virtualenv pode
partilhar somente os bindings GTK/Cairo do sistema com
`--system-site-packages`; NumPy pode ser instalado nesse virtualenv quando já
existir uma ferramenta de instalação nele. Execute a aplicação com:

```bash
.venv/bin/python main.py
```

Os comandos devem usar o mesmo interpretador que fornece GTK4/PyGObject. Um
virtualenv sem `--system-site-packages` não encontra os bindings GTK do sistema.
Se NumPy estiver ausente, o Kai continua desativado e a aplicação regista um
aviso sem impedir os restantes módulos.

Para experimentar a instalação Python num ambiente isolado, com os bindings GTK/Cairo do sistema visíveis:

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install .
.venv/bin/kairos-bar
```

Antes, instale pelos repositórios da distribuição os requisitos nativos GTK 4,
PyGObject e Cairo indicados em `docs/linux-compatibility.md`, além do suporte
`venv` da distribuição quando necessário. Não execute `pip` globalmente nem com
privilégios administrativos. Estes comandos ainda não foram executados para
validar a distribuição. A integração do Desktop Entry dentro de um virtualenv
também não está validada; a instalação de sistema deve ser fornecida por um
pacote Linux nativo.

O identificador GTK/GApplication é `app.kairos.bar`. Preferências, dados e
cache seguem `XDG_CONFIG_HOME`, `XDG_DATA_HOME` e `XDG_CACHE_HOME`, com os
defaults padrão XDG. Na primeira utilização com caminhos personalizados, os
dados existentes nos caminhos antigos são copiados sem apagar a origem.

Os ícones Lucide são SVGs locais em `kairos_bar/assets/icons/hicolor/scalable/actions`; a base Almeida (1911) está em `kairos_bar/data/holy_touch`. Ambos são package-data. Os caminhos antigos `assets/icons` e `data/holy_touch` continuam como symlinks para preservar referências da árvore de desenvolvimento. O conjunto usa tons neutros em repouso e verde nos estados ativos. Créditos e licenças acompanham os recursos.

As Preferências incluem o botão “Encerrar Kairos Bar” em texto vermelho, sem fundo. O X nativo da janela fecha apenas as Preferências. A janela abre com dimensões naturais do conteúdo, sem tamanho inicial fixo, e pode ser redimensionada dentro do mínimo com scroll vertical. Em X11, hints Motif ocultam minimizar/maximizar mantendo fechar/redimensionar; a janela é centralizada após o gestor de janelas concluir a abertura, no monitor da barra. Noutros backends GTK 4 delega os controlos e o posicionamento ao compositor.

## Estado e limitações do desktop

A aplicação usa uma janela de tipo dock no X11. A altura e o comprimento são personalizáveis; a barra fica centrada junto ao painel, e publica `_NET_WM_STRUT_PARTIAL` para reservar apenas o espaço que ocupa. O tipo dock fica acima das janelas comuns e a janela não tem moldura nem controlos de minimizar.

Em sessões GNOME/Mutter Wayland, se `DISPLAY` indicar um XWayland disponível e `GDK_BACKEND` não tiver sido definido pelo utilizador, o arranque seleciona o backend GTK X11 para utilizar esses mesmos hints EWMH através do XWayland existente. Isto não inicia outro compositor. O funcionamento do protocolo de dock deve ser validado na sessão gráfica concreta; se o XWayland não estiver disponível, a aplicação não abre como janela comum. Em compositores Wayland que suportam Layer Shell, a aplicação usa esse protocolo diretamente quando a biblioteca GTK4 Layer Shell está instalada.

As preferências usam `$XDG_CONFIG_HOME/kairos-bar/settings.json` (por omissão
`~/.config/kairos-bar/settings.json`). A cor de fundo da barra começa em preto
opaco e pode ser escolhida com opacidade no seletor ou introduzida em HEX
(`#RRGGBB`/`#RRGGBBAA`) e `rgba(R, G, B, A)`. Os menus mantêm superfícies
opacas. Altura, tamanho dos ícones e comprimento são ajustáveis em tempo real e
persistem após reiniciar. Os ícones são limitados pela altura útil da barra; o
comprimento é limitado pelo espaço mínimo necessário ao conteúdo. Os botões da
barra são transparentes. A integração de Glassmorphism/blur foi abandonada para a interface GTK/Linux;
o modo de fundo configurável usa RGBA e não é apresentado como blur. A porta
Windows é independente e experimenta o Acrylic nativo do DWM, com fallback opaco.

A localização predefinida das conversões usa o diretório `Documents` anunciado
por GLib (`Documents/Kairos Bar/Conversions`). Se o ambiente não anunciar esse
diretório, usa `XDG_DATA_HOME/kairos-bar/conversions`; não pressupõe que exista
`~/Downloads`.

Para recursos instalados, CSS, ícones e a base SQLite Almeida (1911) são
resolvidos a partir do pacote Python instalado. A matriz de dependências, os
protocolos detetados e os limites de cada ambiente estão em
[`docs/linux-compatibility.md`](docs/linux-compatibility.md).

## Plano de implementação

1. **Fundação:** aplicação GTK, janela adaptável, posicionamento X11, relógio e preferências persistentes — concluída.
2. **Interface:** CSS, cor de fundo RGBA configurável, ícones Lucide, tooltips, popovers e transições; Glassmorphism/blur foi abandonado por decisão do utilizador — implementação atualizada, validação gráfica pendente.
3. **Ferramentas:** implementação presente no código — controlos MPRIS, conversões, histórico de cores, timer/Pomodoro e histórico de clipboard. A pipeta do ecrã solicita a captura de um pixel através de `org.freedesktop.portal.Screenshot.PickColor`; necessita de um backend XDG Desktop Portal que implemente esse método. Sem suporte do portal, a captura informa o erro e não simula a seleção.
4. **Produtividade:** implementação presente no código para notificações agendadas, pesquisa de aplicações e ficheiros, calculadora e conversores básicos. A presença destas funções no código não comprova a integração em todos os ambientes Linux.
5. **Kairos Flow:** perfis de módulos com aplicação manual e sugestões contextuais X11 opcionais — implementação inicial concluída; validação gráfica pendente.
6. **Holy Touch:** módulo opcional de Daily Verses e Daily Walk, com horários locais, histórico, favoritos e acompanhamento diário. Daily Verses usa exclusivamente Almeida (1911), incluída localmente em SQLite.
7. **Polimento:** integração de desktop, acessibilidade, robustez e documentação.

O estado confirmado dos testes, dos pacotes e dos cenários gráficos está em
[`docs/compatibility-matrix.md`](docs/compatibility-matrix.md). Testes
automatizados da árvore-fonte não substituem a validação visual da Dock nem os
testes de instalação, atualização e remoção dos pacotes.

Na execução de 1 de dezembro de 2026, a suite da árvore-fonte teve 198 testes,
sem falhas e com 10 ignorados. A matriz identifica o teste fora do âmbito e as
limitações de display; este resultado não valida a instalação dos DEBs.

### Holy Touch — Almeida (1911)

Daily Verses usa somente **Almeida (1911)**, identificada na folha de rosto de *A Biblia Sagrada, Contendo o Velho e o Novo Testamento* como “Edição Revista e Corrigida”, Lisboa, 1911. A mesma folha informa “First Edition, 1900” e “6,000 reprinted 1911”. O texto foi obtido do [Project Gutenberg, eBook #62383](https://www.gutenberg.org/ebooks/62383), e está incluído localmente em `kairos_bar/data/holy_touch/almeida_1911.sqlite`; a aplicação não consulta API.Bible, não requer chave de API e funciona offline.

O hash SHA-256 do arquivo-fonte bruto é verificado e registado no banco. A transcrição pública utilizada para estruturar livros e capítulos documenta 66 livros, 1.189 capítulos e 31.104 versículos. Ela aplica correções estruturais de numeração em limites de versículos, sem alterar as palavras; os detalhes e a atribuição estão em `kairos_bar/data/holy_touch/ATTRIBUTION.md`. A transcrição dos dados estruturados é CC0 1.0; o texto da edição histórica é identificado como domínio público.

### Fase 8 — Interações físicas e lembrete das 18h

O carinho continua baseado apenas no movimento local sobre o Kai; abrir ou fechar o popover não cancela o tracker. Um gesto separado `Gtk.GestureDrag` move o Kai pela zona livre atual. A física em `kai_movement.py` mantém aceleração/inércia e devolve o Kai ao ponto de repouso por uma mola amortecida, limitada à mesma zona. Arrastos manuais não alteram as expressões faciais e têm prioridade abaixo de DnD e processamento.

O sétimo arrasto manual concluído apresenta “Gostas muito, né?” pela bolha existente. A contagem, o ID do último evento e o cooldown de uma hora ficam na memória local `$XDG_DATA_HOME/kairos-bar/kai/personality.json` (por omissão `~/.local/share/kairos-bar/kai/personality.json`). Arrastos durante o cooldown não são acumulados.

Para o lembrete de versículo das 18h, a aplicação consulta e acompanha `GetActive`/`ActiveChanged` de `org.gnome.ScreenSaver`, usando `org.freedesktop.ScreenSaver` como fallback. O evento do dia é guardado em `$XDG_CONFIG_HOME/kairos-bar/settings.json` (por omissão `~/.config/kairos-bar/settings.json`) antes de ser entregue à thread GTK. Se a sessão estiver bloqueada, a fila local só é esvaziada após o sinal de desbloqueio; o horário das 18h também pode ser recuperado até ao fim do mesmo dia. A entrega verifica o proprietário D-Bus `org.freedesktop.Notifications` de forma assíncrona antes de enviar a notificação nativa.

Se nenhum serviço de bloqueio responder, o estado da sessão é desconhecido: a aplicação não infere bloqueio a partir de inatividade, e não pode garantir adiamento até ao desbloqueio. Se o serviço de notificações estiver ausente, a aplicação não bloqueia; mantém o versículo pendente e tenta novamente no ciclo já existente de lembretes. A entrega depende de o Holy Touch e os versículos estarem ativados.

## Licença e distribuição

O Kairos-Bar é distribuído sob a GNU General Public License v3.0 ou posterior
(GPL-3.0-or-later). O texto integral está em `LICENSE`.

A análise da origem do núcleo neural considerado para integração está em
`THIRD_PARTY_NOTICES.md`.

Ao redistribuir código objeto do Kairos-Bar, disponibilize o Código-Fonte
Correspondente da versão distribuída por um dos meios previstos na secção 6
da GPLv3. Preserve os avisos de licença e as atribuições dos recursos incluídos.


## Synapse local (Windows)

A variante inclui o modelo Qwen3-0.6B na pasta models/qwen3-0.6b. O script
`tools/windows/build_alpha.ps1` descarrega, se necessário, o GGUF Q4_K_M do
repositório Unsloth e valida o SHA-256 antes de empacotar. O servidor
llama-server.exe é iniciado apenas quando a primeira mensagem é enviada e
escuta exclusivamente em 127.0.0.1. Para indicar uma instalação própria do
llama.cpp, define KAIROS_LLAMA_SERVER com o caminho completo para
llama-server.exe. O processo é encerrado ao sair da aplicação; se a janela
de conversa ficar sem atividade durante cinco minutos, o servidor é encerrado
e será iniciado novamente na próxima mensagem.

As configurações e dados desta variante usam o identificador
kairos-bar-synapse, separado da instalação Kairos Bar normal.

### Windows browser extension

The expanded browser extension is in browser-extension/. Install it in the
browser, note its Chromium extension ID, then run
python tools/windows/install_browser_native_host.py --chromium-extension-id ID
(or add --firefox for Firefox). The native host stores local category,
hostname and event metadata in independent KB/KBS cache locations.
