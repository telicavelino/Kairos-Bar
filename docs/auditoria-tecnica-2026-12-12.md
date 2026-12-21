# Auditoria técnica e de segurança — Kairos-Bar Linux

**Data:** 12 de dezembro de 2026  
**Alvo:** código-fonte Linux em `Kairos Bar (Linux)`, estado de trabalho existente durante a auditoria.  
**Tipo:** auditoria estática, testes dinâmicos controlados e verificação de empacotamento.  
**Alterações na auditoria inicial:** nenhuma. Após pedido explícito de remediação, as correções e os testes adicionados estão registados na secção 9.

## 1. Resumo executivo

A auditoria inicial encontrou 13 defeitos e lacunas. Após a remediação, 245 testes passaram na execução integral final; os detalhes das correções, testes de regressão e limitações residuais estão na secção 9. Os problemas históricos identificados foram:

1. Escrita fora da pasta de configurações através de link simbólico previsível em `settings.tmp`.
2. Conversão de ficheiros que segue links simbólicos quebrados e escreve fora da pasta de destino.
3. Histórico do Clipboard que pode apagar um caminho arbitrário se um registo persistido contiver um caminho manipulado.
4. Cancelamento de conversões que não cancela a fila e não termina o processo externo.
5. Configuração JSON válida, mas com tipos incorretos, que pode impedir o arranque da janela.
6. Configuração JSON corrompida que é substituída na primeira gravação, sem cópia de recuperação.
7. Calculadora vulnerável a expressões de potência aninhadas que podem consumir memória excessiva na thread GTK.
8. Clipboard sem limites equivalentes para imagens e texto, com filtragem incompleta de credenciais.
9. Construtor DEB que inclui 27 ficheiros de backup no pacote.

**Conclusão atualizada:** os 13 itens foram corrigidos ou mitigados no código. A-12 mantém uma limitação residual de DNS rebinding; os restantes limites conhecidos estão descritos na secção 9. Isto não equivale a uma certificação de segurança.

## 2. Ambiente e método

Ambiente observado:

- Python 3.12.3
- GTK 4.14.5
- PyGObject 3.48.2
- NumPy 2.5.5 no ambiente virtual
- Pillow 10.2.0 fornecido pelo pacote Ubuntu `10.2.0-1ubuntu1.5`
- Zorin OS 18 / base Ubuntu Noble

Métodos utilizados:

- Inspeção dos módulos de persistência, Clipboard, calculadora, conversores, operações, MPRIS, Kairos Flow e empacotamento.
- Pesquisa de chamadas perigosas, subprocessos, leitura/escrita de ficheiros, caminhos, URLs e exceções.
- Reprodução de defeitos em diretórios temporários, sem usar ficheiros pessoais como alvos.
- Construção de um DEB em diretório temporário e inspeção do conteúdo do pacote.
- Execução da suíte de testes e compilação de todos os módulos.

A árvore Git já continha alterações e backups não commitados de tarefas anteriores. Não fiz reset, checkout, limpeza nem modificação de código existente. Os testes de segurança que criaram ficheiros usaram diretórios temporários e foram removidos no fim.

## 3. Resultados dos testes

- **245 testes automatizados:** 245/245 passaram na execução integral final, já com os testes de regressão.
- **compileall:** aprovado após as alterações.
- **git diff --check:** aprovado após as alterações.
- **Staging do construtor DEB:** teste de regressão confirma que variantes `.bak*` e `.tmp` são excluídas.
- **Permissões reais:** `~/.config/kairos-bar` e a pasta de payloads Clipboard estão em 0700; `settings.json` e os payloads existentes estão em 0600.

A suíte valida os cenários cobertos, mas não substitui fuzzing, análise independente ou revisão contínua de dependências.

## 4. Defeitos encontrados

### A-01 — Escrita arbitrária através de link simbólico em settings.tmp

**Gravidade: Alta — segurança / integridade de ficheiros**  
**Ficheiro:** `kairos_bar/core/settings.py`, linhas 143–152.

O método `Settings.save()` usa sempre o caminho previsível `settings.tmp` e chama `write_text()` sem criar o ficheiro de forma exclusiva nem rejeitar links simbólicos. Se esse caminho for previamente um symlink, Python segue-o e escreve no destino do link. Depois, `replace()` move o próprio symlink para `settings.json`.

**Reprodução controlada:** criei, num diretório temporário, `settings.tmp` como symlink para um ficheiro fora da pasta da aplicação. Uma chamada normal a `Settings.set()` alterou o ficheiro externo e deixou `settings.json` como symlink.

**Condição de exploração:** alguém tem de conseguir criar ficheiros na pasta de configurações da aplicação. A pasta atual tem modo 775; no ambiente observado o grupo primário é privado, mas o risco passa a ser real em diretórios XDG partilhados ou grupos com vários utilizadores.

**Correção recomendada:** criar temporário aleatório no mesmo diretório com `O_CREAT | O_EXCL | O_NOFOLLOW`, permissões 0600, escrever e fazer flush/fsync, e só depois substituir atomicamente o destino. Tornar a pasta privada (0700).

### A-02 — Conversão segue symlink quebrado e escreve fora da pasta escolhida

**Gravidade: Alta — segurança / integridade de ficheiros**  
**Ficheiro:** `kairos_bar/interface/bar/kai_converters.py`, linhas 55–65.

`safe_output_path()` usa `os.path.exists()`. Essa função devolve False para um symlink cujo destino ainda não existe. O conversor considera então esse caminho livre e Pillow, FFmpeg ou pdftotext podem seguir o link e escrever no destino externo.

**Reprodução controlada:** criei `out/photo.jpg` como symlink quebrado para `outside-created-by-symlink.jpg`. `safe_output_path()` devolveu o próprio symlink; a conversão PNG→JPEG terminou com sucesso e criou o ficheiro fora da pasta de saída.

**Correção recomendada:** verificar com `lstat()` e rejeitar qualquer symlink; reservar o nome de saída de forma exclusiva e sem seguir links; escrever primeiro num temporário criado de forma segura e publicar com rename atómico. Não confiar numa verificação `exists()` separada da escrita.

### A-03 — Histórico do Clipboard pode apagar ficheiros fora da sua pasta

**Gravidade: Alta — perda de dados / segurança local**  
**Ficheiro:** `kairos_bar/core/clipboard.py`, linhas 364–370.

`_remove_payload_file()` confia diretamente em `entry["path"]` e chama `unlink()`. O caminho não é verificado contra a pasta `$XDG_DATA_HOME/kairos-bar/clipboard`.

**Reprodução controlada:** passei à função um registo do tipo imagem cujo caminho apontava para um ficheiro temporário sem relação com o Clipboard. O ficheiro foi eliminado.

O histórico é carregado de `settings.json`, e a classe Settings não valida o esquema nem os caminhos dos registos. Um registo manipulado ou corrompido pode, portanto, fazer as ações de limpar histórico ou remover entrada apagarem um ficheiro alheio.

**Correção recomendada:** validar o tipo e o caminho de cada entrada; resolver o caminho e confirmar que fica dentro da pasta privada do Clipboard; rejeitar symlinks e ficheiros que não pertençam à aplicação. Aplicar a mesma validação antes de ler um caminho em `copy()`.

### A-04 — Cancelar uma conversão não cancela a fila nem o processo

**Gravidade: Alta — defeito funcional / recursos**  
**Ficheiros:** `kairos_bar/interface/bar/kai_operations.py`, linhas 122–127 e 153–223; `kairos_bar/interface/bar/kai_converters.py`, linhas 811–835; `kairos_bar/interface/bar/window.py`, método `shutdown()`.

`cancel_current()` define um Event, espera no máximo dois segundos e limpa o Event mesmo que a conversão ainda esteja a decorrer. O conversor não recebe um mecanismo para terminar o subprocesso. Além disso, o `finally` agenda sempre `_start_next()`, que inicia a próxima operação pendente.

**Reprodução controlada 1:** submeti duas operações simuladas. Após cancelar, a primeira ficou CANCELLED, mas a segunda iniciou e terminou DONE.

**Reprodução controlada 2:** simulei uma operação com duração superior a dois segundos. O cancelamento regressou aos dois segundos; quando a operação terminou, o estado final foi DONE, não CANCELLED.

O FFmpeg é iniciado com Popen sem timeout e não existe uma API de shutdown no gestor. O encerramento da janela também não chama um shutdown do gestor de operações. Assim, fechar a aplicação durante uma conversão pode deixar o processo externo a continuar depois do processo GTK.

**Correção recomendada:** distinguir cancelamento da operação atual e cancelamento de toda a fila; impedir novos arranques depois do pedido; marcar pendentes como CANCELLED; guardar o handle do subprocesso e terminar/aguardar o processo; implementar `shutdown()` no gestor e chamá-lo no encerramento do KaiPopover/janela. O Event não deve ser limpo enquanto a operação ainda estiver ativa.

### A-05 — Configurações com tipos inválidos podem impedir o arranque

**Gravidade: Alta — disponibilidade / robustez**  
**Ficheiros:** `kairos_bar/core/settings.py`, linhas 94–128; `kairos_bar/core/timer.py`, linhas 33–49; `kairos_bar/interface/bar/window.py`, linha 150.

Settings aceita qualquer dicionário JSON e faz `self.values.update(stored)`, sem validar os tipos de cada chave. O TimerService assume que `timer_state` é um dicionário e que `deadline` é numérico.

**Reprodução controlada:** com `{"timer_state":"broken"}`, a criação de TimerService falhou com `TypeError: 'str' object is not a mapping`. Com `{"timer_state":{"status":"running","deadline":"yesterday"}}`, falhou ao subtrair uma string ao relógio. TimerService é criado durante a construção da janela principal.

Também confirmei que `clipboard_max_entries` com texto não numérico causa ValueError durante a gravação do histórico, e que `clipboard_history: [null]` viola a suposição de que cada entrada é um dicionário.

**Correção recomendada:** validar e normalizar cada chave no carregamento; rejeitar entradas inválidas individualmente e recuperar os valores padrão. Validar novamente os dados antes de os usar em serviços críticos.

### A-06 — Configuração JSON corrompida é sobrescrita sem backup

**Gravidade: Média — perda de dados**  
**Ficheiro:** `kairos_bar/core/settings.py`, linhas 129–132 e 143–152.

Ao encontrar JSON inválido, Settings apenas regista um aviso e continua com os valores padrão. Não preserva o ficheiro original. Na primeira alteração de qualquer preferência, `save()` substitui o ficheiro corrompido.

**Reprodução controlada:** escrevi JSON inválido num ficheiro temporário; Settings carregou os padrões; depois de `set()`, o conteúdo original desapareceu e não existia backup.

ThemeManager e NotesStore já têm mecanismos de preservação de ficheiros corrompidos. Settings devia seguir o mesmo princípio.

**Correção recomendada:** copiar/quarentenar o original antes da primeira gravação de recuperação e bloquear a substituição caso a preservação falhe.

### A-07 — Calculadora permite potências aninhadas com consumo excessivo de memória

**Gravidade: Média — disponibilidade / bloqueio da interface**  
**Ficheiro:** `kairos_bar/interface/phase4.py`, linhas 393–413.

A validação limita o expoente apenas quando o operando direito é diretamente um `ast.Constant`. Uma potência aninhada, como `9**9**9`, passa pela validação. A expressão é avaliada diretamente no callback do botão GTK, na thread principal.

**Reprodução controlada:** confirmei que a árvore AST de `9**9**9` passa a validação atual. Num subprocesso isolado com limite de memória de 128 MB, a avaliação terminou em MemoryError.

**Correção recomendada:** substituir eval por um avaliador recursivo de AST com limites de profundidade, número de nós, expoentes e tamanho máximo de inteiros/resultados. Aplicar limites antes de executar cada operação.

### A-08 — Clipboard não limita imagens/texto e a filtragem de credenciais é incompleta

**Gravidade: Média — disponibilidade / privacidade**  
**Ficheiro:** `kairos_bar/core/clipboard.py`, linhas 19–29, 176–219, 296–345 e 352–361.

Existe um limite de 64 MB para áudio/vídeo, mas a captura de imagens usa `texture.save_to_png()` sem limite de dimensões ou bytes. Texto copiado também não tem limite de tamanho. O histórico limita o número de entradas não fixadas, mas preserva todas as entradas fixadas; por isso, o total de armazenamento não tem um teto real.

A filtragem de credenciais procura palavras como password, token e api_key, mas não reconhece formatos comuns por prefixo ou estrutura.

**Reprodução controlada:** `looks_sensitive()` devolveu False para exemplos com prefixos `ghp_`, `sk-proj-` e para um token com estrutura JWT; devolveu True para `password=...` e Authorization Bearer.

**Correção recomendada:** impor limites de bytes e dimensões antes de guardar imagens; limitar o tamanho do texto; impor quota total em disco incluindo entradas fixadas; melhorar a deteção de padrões conhecidos e deixar claro que filtragem heurística não garante deteção de todos os segredos. Considerar uma opção de captura desligada por padrão ou exclusão temporária por aplicação.

### A-09 — Permissões de configurações e Clipboard são mais abertas do que necessário

**Gravidade: Média — hardening de privacidade**  
**Caminhos observados:** `~/.config/kairos-bar/settings.json`, `~/.config/kairos-bar`, `~/.local/share/kairos-bar/clipboard`.

No ambiente atual, Settings foi criado com modo 664 e a pasta da aplicação com 775; os payloads do Clipboard também foram criados com 664 e a pasta com 775. O ficheiro de configurações contém histórico de texto e URIs do Clipboard.

**Contexto importante:** no computador auditado, `/home/telicavelino` está em modo 750 e `~/.local/share` em 700, pelo que outros utilizadores locais não conseguem atravessar os diretórios atuais. Não observei uma exposição direta a outros utilizadores nesta configuração concreta. Ainda assim, os modos dos ficheiros não são de menor privilégio e tornam-se relevantes com grupos partilhados, permissões de home diferentes ou XDG personalizado.

**Correção recomendada:** pastas privadas 0700 e ficheiros privados 0600; criar temporários também com 0600. O código não deve depender do umask do utilizador.

### A-10 — O construtor DEB inclui backups do código no pacote

**Gravidade: Média — qualidade de release / exposição de código antigo**  
**Ficheiro:** `debian/build_deb.py`, linhas 20–27.

A função `copy_tree()` ignora pycache, bytecode e tests_fase3, mas não ignora ficheiros `.bak*`.

**Reprodução controlada:** construí um DEB num diretório temporário e inspecionei o arquivo. O pacote continha 27 ficheiros de backup dentro de `/usr/lib/python3/dist-packages/kairos_bar`.

**Correção recomendada:** excluir explicitamente `*.bak`, `*.bak-*`, `*.bak.*` e outros artefactos temporários do staging. Adicionar um teste ao construtor que falhe se o pacote contiver backups, testes ou ficheiros de desenvolvimento.

### A-11 — Sugestões do Kairos Flow leem o título da janela e podem dar falsos positivos

**Gravidade: Baixa — privacidade / precisão**  
**Ficheiro:** `kairos_bar/core/kairos_flow.py`, linhas 47–67.

A função consulta `WM_CLASS` e também `_NET_WM_NAME`, que é o título da janela. Depois procura termos com `substring in properties`. Por exemplo, a palavra `code` também aparece dentro de `decode`, podendo sugerir Developer Mode por causa do título, mesmo quando a aplicação não é um editor.

A funcionalidade está protegida por opt-in, e o título não é guardado como histórico. Mesmo assim, a leitura do título deve ser explicitada na documentação de privacidade.

**Correção recomendada:** usar apenas WM_CLASS quando possível, comparar identificadores normalizados por token e executar a consulta X11 fora da thread principal GTK.

### A-12 — Carregamento de artwork aceita destinos controlados pelo leitor MPRIS

**Gravidade: Baixa a média — superfície SSRF / disponibilidade**  
**Ficheiro:** `kairos_bar/interface/phase3.py`, linhas 260–308.

O URL de artwork vem dos metadados MPRIS. URLs HTTP/HTTPS são pedidos diretamente e podem redirecionar; não existe restrição explícita a hosts externos. Para outros esquemas, `Gio.File.load_contents(None)` não recebe cancellable nem timeout. O caminho HTTP tem limite de leitura de 16 MiB, mas caminhos locais e outros esquemas não têm limite equivalente.

Um leitor MPRIS local malicioso ou comprometido pode fazer a aplicação tentar aceder a endpoints locais/privados ou manter um worker ocupado.

**Correção recomendada:** aceitar apenas esquemas necessários, limitar redirecionamentos e destinos privados, impor timeout/cancelamento também no backend GIO e aplicar um limite de bytes para todas as origens.

## 5. Dependências e verificações de segurança

- O ambiente virtual usa NumPy 2.5.5.
- Pillow é importado de `/usr/lib/python3/dist-packages`, não de uma cópia PyPI isolada no venv. O pacote instalado é `10.2.0-1ubuntu1.5`.
- A versão Ubuntu instalada corresponde à versão Noble corrigida indicada no aviso oficial USN-9064-1 de 12 de novembro de 2026. Portanto, não classifiquei os CVEs corrigidos nesse aviso como vulnerabilidades abertas nesta máquina.
- O scanner `pip-audit` não está instalado; também não encontrei Ruff, Mypy, Bandit ou Semgrep. Não foi possível produzir uma certificação automatizada completa das dependências.
- Não encontrei `shell=True`, `os.system()`, `pickle.load()` nem `yaml.load()` no código principal. Os subprocessos encontrados usam listas de argumentos, o que reduz o risco de injeção de shell.
- A base SQLite da Bíblia é aberta em modo read-only.
- NotesStore usa temporários exclusivos com modo 0600; a memória de personalidade usa NamedTemporaryFile. Esses são bons padrões a reutilizar em Settings.

## 6. Lacunas de testes

Não encontrei testes dedicados para:

- `TimerService`
- `ClipboardHistory` (captura, filtragem, quotas, remoção e caminhos)
- `Settings` (schema, recuperação de corrupção, permissões e escrita atómica)
- cancelamento e encerramento de `KaiOperationManager`
- symlinks em diretórios de saída
- staging de release sem backups

Também não encontrei configuração de CI, cobertura ou ferramentas de lint/security no repositório.

## 7. Ordem recomendada de correção

1. **Primeiro:** A-01, A-02 e A-03 — impedir escrita/remoção fora dos diretórios autorizados.
2. **Segundo:** A-04 — corrigir cancelamento, fila e encerramento dos subprocessos.
3. **Terceiro:** A-05 e A-06 — validar e preservar configurações.
4. **Quarto:** A-07 e A-08 — impor limites de recursos à calculadora e ao Clipboard.
5. **Quinto:** A-09 e A-10 — permissões privadas e pacote limpo.
6. **Depois:** A-11 e A-12 — precisão e isolamento do contexto/artwork.
7. Criar testes de regressão para cada correção antes de alterar a implementação.

## 8. Fontes de segurança consultadas

- Ubuntu Security Notice USN-9064-1 — Pillow vulnerabilities, 12 Nov 2026: https://ubuntu.com/security/notices/USN-9064-1
- Ubuntu Noble package changelog for Pillow 10.2.0-1ubuntu1.5: https://lists.ubuntu.com/archives/noble-changes/2026-November/060864.html
- NumPy 2.5.5 package vulnerability status: https://security.snyk.io/package/pip/numpy

---

**Estado da auditoria inicial:** os defeitos foram identificados e reproduzidos em ambiente controlado. A remediação posterior está registada na secção 9.

### A-13 — Teste GTK de alteração de tema é intermitente

**Gravidade: Baixa — fiabilidade da suíte**  
**Ficheiro:** `tests/test_theme_notes.py`, teste `test_open_close_and_live_theme_change_preserve_editor_content`.

Durante a auditoria, uma execução integral falhou uma vez na asserção da cor do tema claro: o valor lido ainda era o valor escuro. A execução isolada passou e uma segunda execução integral também passou (225 testes).

O teste atual altera o CSS provider e lê imediatamente `controller.root.get_color()`, sem garantir que o ciclo de estilo GTK foi processado. A hipótese mais provável é uma condição de timing/atualização do estilo, mas ainda não está provado se é apenas o teste ou se existe uma latência visível na atualização do tema.

**Correção aplicada:** o teste agenda a leitura da cor após o ciclo de atualização do estilo GTK e fecha o popover depois da leitura. A execução integral final passou.

## 9. Remediação aplicada — 12 de dezembro de 2026

A auditoria inicial não alterou o código. Após o pedido de correção, foram aplicadas alterações aos módulos abaixo e adicionados testes de regressão. O estado do relatório passa a ser o seguinte:

| ID | Estado | Alteração aplicada |
|---|---|---|
| A-01 | Corrigido | Settings.save() usa temporário aleatório exclusivo, permissões 0600, fsync e substituição atómica; a pasta de configurações passa a 0700. |
| A-02 | Corrigido | safe_output_path() reserva nomes com O_EXCL e O_NOFOLLOW; links simbólicos existentes, inclusive quebrados, são tratados como colisões. |
| A-03 | Corrigido | Leituras, cópias e remoções do Clipboard validam a pasta de destino, rejeitam symlinks e limitam a operação a payloads da própria aplicação. |
| A-04 | Corrigido | Cancelamento encerra o lote, marca pendentes como cancelados, termina grupos de processos externos e é invocado no encerramento da janela. FFmpeg, LibreOffice, pdftotext e GStreamer observam cancelamento; o cancelamento no GTK não bloqueia a interface. |
| A-05 | Corrigido | Settings valida tipos, limites e enums do estado do temporizador; valores inválidos são ignorados e Settings.set() recusa valores inválidos para chaves conhecidas. |
| A-06 | Corrigido | JSON inválido ou com raiz de tipo incorreto é preservado numa cópia .corrupt-* antes da recuperação. Se não for possível preservar o original, a gravação de recuperação é bloqueada. |
| A-07 | Corrigido | _safe_calculate() deixou de usar eval; agora percorre uma gramática aritmética restrita, com limites de profundidade, nós, expoentes e tamanho de inteiros. |
| A-08 | Corrigido | Clipboard usa leitura em fluxo com limites de bytes para texto, imagens e mídia; imagens são validadas por dimensões antes da descodificação completa; há quota agregada, limite de entradas e padrões adicionais de credenciais. |
| A-09 | Corrigido | Pastas de configuração e payloads passam a 0700; ficheiros existentes e novos passam a 0600, sem depender do umask. |
| A-10 | Corrigido | O construtor DEB ignora .bak, variantes .bak-*, .bak.*, .tmp e ficheiros de desenvolvimento; foi adicionado teste ao staging. |
| A-11 | Corrigido | Kairos Flow consulta apenas WM_CLASS, compara tokens exatos e executa xprop num worker, entregando o resultado à thread GTK. |
| A-12 | Mitigado | Artwork aceita apenas esquemas necessários; limita tamanho de cache, ficheiros locais e respostas HTTP; rejeita endereços não públicos na resolução inicial e em redirecionamentos. |
| A-13 | Corrigido | O teste de tema aguarda o processamento do estilo GTK antes de comparar a cor calculada. |

### Limitações residuais conhecidas

- A validação de destino HTTP faz resolução DNS antes do pedido, mas uma mudança maliciosa de DNS entre a validação e a ligação (DNS rebinding) não fica matematicamente eliminada sem uma camada de transporte que fixe o IP validado e preserve a validação TLS/Host. O artwork corre em worker, usa timeout e limites de bytes; não é uma sandbox de rede.
- A filtragem de segredos do Clipboard é heurística: padrões conhecidos são bloqueados, mas nenhum filtro local consegue reconhecer todas as credenciais possíveis.
- O Clipboard rejeita imagens acima do limite de bytes ou de 16 milhões de pixels antes de as descodificar por completo. A própria leitura do formato pode ainda consumir recursos do fornecedor GTK antes de o fluxo ser entregue à aplicação.
- A auditoria não equivale a certificação de segurança. Os scanners Ruff, Mypy, Bandit, Semgrep e pip-audit não estavam instalados no ambiente; a suíte e as verificações estáticas não substituem uma auditoria independente.

### Testes de regressão adicionados

- Escrita de Settings contra symlink plantado, permissões, validação de timer e preservação de JSON inválido.
- Rejeição de caminhos e symlinks externos no Clipboard, padrões de tokens, limites e armazenamento de imagens.
- Reserva segura de nomes de saída, incluindo symlink quebrado.
- Cancelamento de lote, encerramento do gestor e terminação de processo filho.
- Rejeição de potências aninhadas e limites da calculadora.
- Exclusão de backups do staging DEB.
- Correspondência exata de classes de janela e bloqueio de destinos de rede privados no artwork.
