# Avisos de terceiros

## Pestinha — núcleo neural considerado para integração

- Projeto de origem: Pestinha, versão 0.8.0 na cópia auditada.
- Repositório público identificado: https://github.com/mille-okws/pestinha
- Módulo de origem: `pestinha/core/nervous_system.py`.
- O projeto declara GPL-3.0-or-later para o código.
- A conta `mille-okws` é apenas a conta publicadora identificada no GitHub; não
  é identificada como titular, proprietário ou maintainer do Kairos Bar.
- A cópia local auditada não contém metadados Git. O módulo não contém aviso
  individual de copyright ou autor. A titularidade legal individual do módulo
  não foi confirmada.
- Avelino Cuenhe Télica é o titular declarado do código original do Kairos Bar.
  Essa titularidade não se estende ao módulo de terceiros: o titular individual
  do módulo Pestinha continua por confirmar.
- O núcleo original está integrado em `kairos_bar/core/_vendor/pestinha/core/nervous_system.py`
  e validado isoladamente; o runtime GTK executa-o num worker. As saídas motoras
  ainda não estão ligadas às expressões visuais do Kai.

## Qwen3-0.6B GGUF — modelo incluído no pacote KBS Windows

- Modelo: `Qwen3-0.6B-Q4_K_M.gguf`.
- Repositório de quantização: https://huggingface.co/unsloth/Qwen3-0.6B-GGUF
- Modelo base: Qwen/Qwen3-0.6B.
- Licença declarada pelo repositório do modelo GGUF: Apache License 2.0.
- O ficheiro `models/qwen3-0.6b/LICENSE-Qwen3.txt` contém a licença do modelo base.

## llama.cpp — runtime local incluído no pacote KBS Windows

- Projeto: https://github.com/ggml-org/llama.cpp
- Build de origem: b13171 (binários Windows CPU).
- Licença: MIT.
- O ficheiro `tools/llama.cpp/win-cpu/LICENSE-llama.cpp` contém o texto da licença.
- A licença do runtime LLVM OpenMP está em `tools/llama.cpp/win-cpu/LICENSE-LLVM-OpenMP`.
