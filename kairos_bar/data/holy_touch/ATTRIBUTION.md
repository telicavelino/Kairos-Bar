# Atribuição e proveniência — Almeida (1911)

## Edição utilizada

- Título: *A Biblia Sagrada, Contendo o Velho e o Novo Testamento*.
- Folha de rosto: “Traduzida em Portuguez por João Ferreira d'Almeida”, “Edição Revista e Corrigida”, Lisboa, 1911.
- A própria folha de rosto identifica a tiragem como reimpressão da primeira edição de 1900 (“First Edition, 1900. 6,000 reprinted 1911”).
- Identificação apresentada no Kairos-Bar: **Almeida (1911)**.

Isto é a transcrição da edição de Lisboa de 1911. Não é a ARA, NTLH, uma ARC recente, nem uma revisão moderna. A grafia histórica é mantida.

## Fonte e integridade

Fonte primária digital: [Project Gutenberg, eBook #62383](https://www.gutenberg.org/ebooks/62383), arquivo de texto `pg62383.txt`.

- URL do texto: <https://www.gutenberg.org/cache/epub/62383/pg62383.txt>
- SHA-256 do arquivo-fonte: `bf9c6053bfb441d117a2a128d4edec9fbe935f415bc8f7bf4e1f3f9121790215`
- Tamanho do arquivo-fonte: 5.161.686 bytes.
- Transcrição e estrutura canónica: [mazza/biblia-arc1911](https://github.com/mazza/biblia-arc1911), manifesto e pipeline públicos. O manifesto identifica a mesma URL upstream, o mesmo SHA-256 e o texto da edição como domínio público; a estruturação está sob CC0 1.0.
- Base local: `almeida_1911.sqlite`, criada a partir desse arquivo verificado, com tabelas de livros, capítulos/versículos e metadados de origem.
- Verificação estrutural: integridade SQLite `ok`; 66 livros, 1.189 capítulos e 31.104 versículos.

O pipeline da transcrição corrige cinco limites de numeração/versificação assinalados no respetivo controlo de qualidade. As palavras não são reescritas por essas correções; os detalhes ficam no campo `verse_numbering_notes` dos metadados SQLite. O texto bruto arquivado pelo Project Gutenberg não foi editado. O eBook informa que a edição é de domínio público nos EUA e em muitos outros lugares, mas recomenda que utilizadores verifiquem a lei local.

## Avaliação de domínio público

João Ferreira d'Almeida morreu em 1691. A Lei angolana n.º 15/14, artigos 72 e 73, prevê em geral proteção patrimonial durante a vida do autor e 70 anos após a morte, e um prazo de 70 anos para obras coletivas, anónimas ou sob pseudónimo contado da publicação/produção, conforme aplicável. A edição identificada foi publicada em 1911 e a tradução do autor é muito anterior; ambos os prazos estão ultrapassados. O artigo 76 permite o uso de obras no domínio público com menção do autor e respeito pela integridade. Esta é a base documentada para a inclusão e distribuição em Angola; o Kairos-Bar preserva a atribuição e a grafia, sem incorporar uma revisão moderna.

Fontes para a avaliação:

- [Lei n.º 15/14, de 31 de julho — texto integral](https://lex.ao/docs/assembleia-nacional/2014/lei-n-o-15-14-de-31-de-julho/)
- [Biografia de João Ferreira de Almeida — Sociedade Bíblica do Brasil](https://www.sbb.org.br/descobertas-arqueologicas/os-originais-da-biblia/historia-da-biblia-sagrada/historia-da-biblia-sagrada/a-biblia-em-portugues/historia-da-biblia-sagrada/a-biblia-em-portugues/joao-ferreira-de-almeida)

## Identificadores de integridade do pacote local

- SHA-256 de `almeida_1911.sqlite`: `baee5ab7bf439f966fff334705df798aade79eddbb1c18c041291e816964a090`
- SHA-256 do parser `pipeline/build_canon.py` da transcrição: `b036cfd5f8c572cec38f423cb039fe46dea5cb3bc94532dc91d4137ead02d01b`
- SHA-256 do catálogo `pipeline/books.py` da transcrição: `9a0fba7cd5c5b39e8db402fbff0657dd94bb9cd1ff3659fdce068a1f9cb66541`

Os hashes dos dois scripts também constam nos metadados SQLite. Podem ser comparados aos arquivos públicos em `pipeline/` do repositório de transcrição.
