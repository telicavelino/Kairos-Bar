# Testes Fase 3 — TEMPORÁRIOS

> **ATENÇÃO:** Esta pasta contém apenas protótipos isolados criados para a Fase 3 (Testes Técnicos Controlados).
>
> - Não modificam nenhum ficheiro existente do Kairos Bar.
> - Não modificam o Pestinha.
> - São completamente removíveis.
> - Não devem ser importados por nenhum módulo da aplicação principal.

## Ficheiros

| Ficheiro | Objetivo |
|---|---|
| `test_01_rendering.py` | GTK 4 + Cairo: renderização de rosto simples |
| `test_02_animation.py` | Animações: piscar, fechar olhos, abrir boca |
| `test_03_dnd.py` | Drag and Drop com `Gtk.DropTarget` |
| `test_04_popover.py` | Popover ancorado a widget numa barra |
| `test_05_images.py` | Conversão de imagens com Pillow |
| `test_06_video.py` | Conversão de vídeo com FFmpeg (subprocess) |
| `test_07_docs.py` | Conversão de documentos com LibreOffice headless |
| `test_08_async.py` | Integração async + GTK com GLib.idle_add |
| `test_09_integration.py` | Fluxo completo integrado (protótipo) |

## Como executar

```bash
cd ../..
python3 kairos_bar/tests_fase3/test_01_rendering.py
```

## Remoção

Apagar toda a pasta `kairos_bar/tests_fase3/` remove todos os testes sem afetar o projeto.
