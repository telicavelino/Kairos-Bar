# Kairos Bar Synapse para Windows — 0.1.7a1 Alpha

Pacote Windows separado da edição Standard (KB). Esta distribuição contém a aplicação KBS (Synapse), o modelo local Qwen3-0.6B Q4_K_M e o runtime CPU do llama.cpp.

## Incluído

- Dock Qt/PySide6 com integração Win32/DWM, Preferências e Kai.
- Ecrã de boas-vindas HTML/CSS com Qt WebEngine no Windows nativo.
- Kai com interação, movimento e animações.
- Arrastar e largar ficheiros para conversão.
- Bíblia Almeida 1911 offline e Holy Touch.
- Notas, lembretes, temporizador/Pomodoro e histórico da área de transferência.
- Synapse local com Qwen3-0.6B (Q4_K_M) e llama.cpp CPU; o servidor inicia apenas na primeira mensagem e escuta em 127.0.0.1.
- Executável PyInstaller em modo onedir; manter a pasta `_internal` junto ao EXE.

## Instalação

Descarregue `Kairos-Bar-KBS-Windows-0.1.7a1-ALPHA.zip`, extraia a pasta completa e execute `Kairos Bar Synapse 0.1.7a1 ALPHA.exe`. Não mova o EXE para fora da pasta `_internal` e restantes ficheiros. O modelo Qwen já vem incluído; não é necessário descarregá-lo separadamente.

## Validação

O executável GUI de 64 bits foi construído num runner Windows nativo do GitHub Actions com Python 3.12 e PyInstaller. O runtime local foi testado separadamente sob Wine com o modelo Qwen3-0.6B: o llama-server iniciou, o endpoint /health devolveu ok e um teste de chat completion devolveu OK. O ZIP publicado passou no teste de integridade e tem checksum SHA-256 incluído. A validação gráfica/funcional em Windows 11 nativo continua pendente, incluindo DPI/múltiplos monitores, Acrylic, arranque automático e WebEngine. Esta versão é Alpha e pode conter falhas.
