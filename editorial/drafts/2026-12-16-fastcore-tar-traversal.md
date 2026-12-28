---
title: "fastcore, CVE-2026-65320 e a fronteira de confiança ao extrair TAR"
description: "Por que path traversal em arquivos TAR ameaça pipelines Python e como desenhar uma etapa de extração com quotas, staging, invariantes e testes adversariais."
category: "Segurança"
date: "2026-12-16"
minutes: 19
tags: ["Python", "Segurança", "CVE", "Supply Chain", "Path Traversal", "TAR", "Filesystem", "Atomicidade"]
cover: "/images/2026-12-16-fastcore-tar-traversal-cover.svg"
coverAlt: "Arquivo TAR com caminho ../ fora da raiz de extração, bloqueado antes de atingir os arquivos da aplicação."
draft: true
---

## Parte 1 — Quando um pacote de dados vira uma operação de escrita arbitrária

### O fato verificável, sem pânico nem certeza fabricada

Em 16 de dezembro de 2026, o CERT-In publicou a nota **CIVN-2026-0613** sobre o **CVE-2026-65320**, um problema de *path traversal* (travessia de diretórios) na função `untar_dir()` de `fastcore.xtras`. O alerta descreve arquivos TAR especialmente preparados que podem levar a escrita fora da pasta pretendida. A nota lista como afetadas versões até **2.2.44**; a [apuração do BleepingComputer, publicada em 14/12](https://www.bleepingcomputer.com/news/security/critical-python-fastcore-flaw-unpatched-5-months-after-disclosure/) cita o pesquisador Rahul Karne dizendo que observou implementação vulnerável também em versões posteriores, até 2.3.20. Atualização de 22/12: o [registro reproduzido pela Tenable](https://www.tenable.com/cve/CVE-2026-65320), atualizado em 17/12, inclui até 2.3.20; a [análise independente da Phoenix Security](https://phoenix.security/fastcore-tar-slip-cve-2026-65320/) relata código equivalente em 2.3.21. Não inferimos uma versão corrigida a partir desses intervalos. Há, portanto, diferença entre o intervalo apresentado pela nota oficial e o relato do pesquisador: não extrapolaremos a lista do CERT-In como garantia de segurança para versões novas.

Fontes: [CERT-In, 16/12/2026](https://www.cert-in.org.in/s2cMainServlet?VLCODE=CIVN-2026-0613&pageid=PUBVLNOTES01); [BleepingComputer, 14/12/2026](https://www.bleepingcomputer.com/news/security/critical-python-fastcore-flaw-unpatched-5-months-after-disclosure/); [issue do projeto](https://github.com/AnswerDotAI/fastcore/issues/974). A reportagem informa não ter identificado exploração confirmada até seu fechamento — ausência de relato **não** prova inexistência de ataque.

É um bom estudo de arquitetura porque o problema não é específico de um algoritmo de IA. Surge onde dados não confiáveis cruzam uma **fronteira de autoridade**: um arquivo que deveria fornecer conteúdo passa a escolher caminhos de escrita no host. O mesmo risco aparece em recepção de backups, artefatos de CI, plugins, pacotes de ML, logs exportados e processamento assíncrono de anexos.

### Como TAR descreve muito mais que bytes

TAR (*Tape Archive*) é um contêiner com registros de metadados. Cada membro tem, além do conteúdo, campos como nome, tipo, tamanho e eventualmente alvo de link. O leitor consome uma sequência de membros e normalmente materializa pastas e arquivos. Isso significa que o produtor controla **nomes relativos**, entradas com `..`, nomes absolutos, symlinks (links simbólicos), hardlinks e tipos especiais, dependendo do formato e da biblioteca.

Suponha que o serviço extraia em `/srv/imports/job-42`:

| Membro TAR | Caminho pretendido após composição | Resultado de política |
|---|---|---|
| `records/2026.csv` | `/srv/imports/job-42/records/2026.csv` | Permitido |
| `../../app/config.py` | Pode escapar de `job-42` | Bloquear |
| `/etc/cron.d/task` | Absoluto; ignora a raiz | Bloquear |
| `records/latest` do tipo symlink | Pode apontar para fora e afetar membros seguintes | Bloquear no nosso subconjunto |
| `records/2026.csv` repetido | Colisão e sobrescrita não óbvia | Bloquear |

Checar apenas se a string começa com a pasta base é insuficiente: `/srv/imports/job-420` também começa com `/srv/imports/job-42`. Normalizar o path **depois** de escrever é tarde. Validar uma vez e usar depois com symlinks mutáveis introduz **TOCTOU** (*time-of-check to time-of-use*): o estado observado na checagem pode ser alterado antes da escrita.

![Modelo de ameaça: membros permitidos e proibidos, staging privado e publicação de diretório.](/radar-tech-diario/images/2026-12-16-fastcore-tar-traversal-flow.svg)

*Reconstrução conceitual original. Não é figura oficial do fastcore ou do CVE. Base técnica: [nota CERT-In](https://www.cert-in.org.in/s2cMainServlet?VLCODE=CIVN-2026-0613&pageid=PUBVLNOTES01) e [documentação de tarfile](https://docs.python.org/3/library/tarfile.html).*

### De path traversal a supply-chain compromise

Uma aplicação pode baixar o pacote sem erro de rede, verificar que é um arquivo TAR bem formado e ainda assim comprometer sua própria pasta. Integridade de transporte (TLS) não significa segurança do conteúdo. Uma assinatura criptográfica confirma procedência de um publisher, mas não demonstra que todos os caminhos de extração são inofensivos. **SBOM** (*Software Bill of Materials*, inventário de componentes) identifica dependências; ele ajuda na resposta a vulnerabilidades, mas não substitui validação de dados no runtime.

O cenário agrava-se quando o processo executa como usuário privilegiado, compartilha volumes com código executável ou recarrega módulos modificados por arquivos importados. O nível de impacto depende das permissões e do caminho que a aplicação efetivamente consome; não se deve anunciar execução remota de código como efeito inevitável de qualquer entrada hostil.

### Política de extração: uma allowlist, não um filtro cosmético

Nossa proposta aceita **somente USTAR não comprimido, diretórios e arquivos regulares**, com caminhos relativos ASCII simples. Extensões PAX/GNU, sparse e compressão ficam fora do contrato por decisão de segurança: um parser genérico pode processar metadados ocultos antes de retornar o membro lógico. Recusamos links de qualquer espécie, devices, duplicatas e nomes suspeitos. O sistema captura o upload em um snapshot privado com limite de bytes, valida todos os cabeçalhos desse snapshot **antes** da materialização, contabiliza bytes reais **durante** a cópia e usa staging privado no mesmo filesystem para evitar que uma extração parcial se torne visível como um pacote válido.

Há dois pontos independentes: **segurança de caminho** e **controle de recursos**. Um TAR com nomes corretos ainda pode anunciar muitos membros, arquivos gigantes, descompressão cara e exaustão de disco/CPU. Controlar bytes do upload, número de membros, nós da árvore (inclusive diretórios implícitos), profundidade, arquivos e tamanho total declarado reduz risco. A proibição de extensões evita a expansão invisível ao contador; a ausência de compressão remove o custo de descompressão. Ainda é necessário impor quotas agregadas do sistema operacional, cgroups e deadlines: múltiplos uploads podem saturar disco/CPU, e o snapshot e o staging coexistem.

Python 3.14 mudou o filtro padrão de extração TAR para `data`. A [documentação oficial](https://docs.python.org/3/library/tarfile.html#extraction-filters) afirma que esse filtro reduz diversas classes de extração insegura, mas não elimina todos os riscos — inclusive consumo de recursos e efeitos parciais. Em Python anterior é recomendável configurar explicitamente `filter="data"` quando a política da aplicação o permitir. Um upgrade do runtime não substitui atualização ou isolamento de uma biblioteca afetada, muito menos uma revisão do uso específico.

### Garantias, trade-offs e limites antes de codificar

- **Atomicidade visível:** leitores só consultam diretórios publicados ao final. O exemplo grava em `stage` e renomeia após concluir; isso não representa uma transação de filesystem durável em caso de queda de energia.
- **Consistência do conjunto:** validar todos os membros previamente evita publicar os primeiros arquivos se houver um caminho malicioso no final da lista. Ainda pode haver falha de I/O depois da pré-validação.
- **Idempotência:** publicar no mesmo destino duas vezes causa erro explícito, não overwrite silencioso. Um produtor real deve usar um identificador de importação único e registrar estado no banco.
- **Isolamento:** o staging de nome aleatório e permissões privadas reduz interferência. Um diretório-pai controlável por agentes externos exige outras garantias.
- **Concorrência:** `os.rename()` pode substituir um diretório vazio mesmo após um teste de existência. O laboratório exige Linux e usa `renameat2(RENAME_NOREPLACE)`, que combina checagem e publicação atomicamente no filesystem; entre workers cooperativos que disputam o mesmo destino, apenas um vence. Se a operação não estiver disponível, falha: não há fallback inseguro. O diretório-pai precisa ser confiável; não protegemos contra processos com acesso arbitrário ao staging nem contra troca da árvore após a publicação.

A escolha de recusar symlinks significa rejeitar backups legítimos que dependam deles. Isso é proposital: para um pipeline de **dados tabulares**, ampliar o formato sem necessidade aumenta a superfície de ataque. Se links forem requisitos de negócio, o threat model e os testes devem mudar, não só a condição `if`.

## Parte 2 — Laboratório: intake de artefatos TAR com staging

### Cenário, arquitetura e contrato

Imagine uma API que recebe um snapshot de dados e precisa disponibilizá-lo para um processador posterior. O formato aceito é USTAR POSIX básico, sem compressão, com arquivos regulares ou pastas; todo pacote inválido deve falhar **sem expor diretório final parcial**. O executor é uma biblioteca Python local; o teste de corrida usa dois processos independentes e o mesmo filesystem real, sem broker, gateway ou banco artificial. O código está em [editorial/drafts/labs/2026-12-16-fastcore-tar-traversal](https://github.com/GrimaG/radar-tech-diario/tree/main/editorial/drafts/labs/2026-12-16-fastcore-tar-traversal) até aprovação da revisão; ao publicar, será promovido para `labs/`.

Requisitos: negar `..` e nomes absolutos, recusar links e tipos especiais, limitar input e árvore, materializar em staging e publicar sem overwrite. O contrato `unpack_data(archive, destination, *, max_files=2000, max_total_bytes=128*1024*1024, max_members=4000, max_nodes=6000, max_depth=16, max_archive_bytes=160*1024*1024)` retorna `(arquivos, bytes escritos)`. `RejectedArchive` indica rejeição de formato/política, `FileExistsError` indica destino ocupado e outros `OSError` indicam falha de I/O ou filesystem incompatível. Não há chamadas remotas nem credenciais.

### Ambiente e instalação

Em Linux com glibc e filesystem que suporte `renameat2(RENAME_NOREPLACE)`, instale [Python 3.12+](https://www.python.org/downloads/). Para execução em Docker, instale [Docker Engine/Desktop](https://docs.docker.com/get-docker/) e [Compose v2](https://docs.docker.com/compose/install/). A versão da imagem no `compose.yaml` é `python:3.12.12-slim`. Em macOS/Windows, use o container Linux (o caminho do workspace precisa suportar a operação de publicação dentro do container; os testes usam diretório temporário). O laboratório usa apenas módulos da biblioteca padrão, entre eles `tarfile`, `ctypes`, `stat`, `re`, `tempfile`, `multiprocessing`, `pathlib`, `os`, `shutil`, `unittest` e `io`, **sem pip**. [Documentação TAR](https://docs.python.org/3/library/tarfile.html) e [unittest](https://docs.python.org/3/library/unittest.html).

Estrutura completa:

```text
editorial/drafts/labs/2026-12-16-fastcore-tar-traversal/
├── safe_extract.py
├── test_safe_extract.py
├── compose.yaml
├── ci.sh
└── README.md
```

O `compose.yaml` define apenas um runner Python de testes, sem simular microserviços. O arquivo `safe_extract.py` implementa o contrato e `test_safe_extract.py` cria TARs sintéticos em diretório temporário. Os arquivos **completos** estão no projeto versionado; abaixo analisamos os trechos que carregam invariantes importantes.

### 1. Capturar o upload e construir o plano de extração

O método `_snapshot` abre somente uma entrada regular, sem seguir symlinks, e copia em blocos de 64 KiB para um arquivo temporário privado. O teto de 160 MiB se aplica aos bytes físicos do TAR, inclusive cabeçalhos e padding; o limite de 128 MiB se aplica aos payloads regulares. O upload deve ser entregue pelo produtor já concluído: o snapshot fixa os bytes lidos, não garante que o produtor não alterou o arquivo durante a captura.

```python
# Em _plan: examinar um cabeçalho de 512 bytes por vez.
if header[257:265] != b'ustar\x0000':
    raise RejectedArchive('somente USTAR sem compressão')
member = tarfile.TarInfo.frombuf(header, 'ascii', 'strict')
if member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE):
    raise RejectedArchive('tipo ou extensão TAR não permitido')
```

O código real envolve a leitura de cabeçalho em tratamento de erro e verifica checksum, tamanho, terminador e ausência de dados não nulos após o fim. O tamanho em bytes do membro determina seu próximo offset alinhado a 512; a função recusa truncamento. Não há `getmembers()`, descompressão nem interpretação de registros PAX/GNU. A lista de membros tem teto de 4.000. Para simplificar compatibilidade e reduzir ambiguidades, cada componente do nome deve ter de 1 a 128 caracteres ASCII da allowlist, começar com letra ou dígito e ter no máximo 16 componentes.

O plano registra todos os prefixos de cada caminho em um mapa de nós com tipo `dir` ou `file`. Arquivos que compartilham uma pasta não consomem duas vezes sua quota; diretórios implícitos também contam. Um conflito entre arquivo e diretório falha independentemente da ordem dos membros. O plano contém apenas offsets do snapshot privado e não possui efeitos no destino. Até 6.000 nós, 2.000 arquivos e 128 MiB de payload são permitidos por padrão.

### 2. Materializar em staging e publicar sem race condition

```python
# Em unpack_data, após captura e validação:
stage = Path(tempfile.mkdtemp(prefix='.tar-stage-', dir=parent))
try:
    # ... usa somente offsets e caminhos aprovados do snapshot privado
    # ... grava em blocos de 64 KiB com modo exclusivo "xb" e fsync
    _publish_noreplace(stage, destination)
    return files, written
except BaseException as exc:
    try:
        shutil.rmtree(stage)
    except OSError as cleanup:
        exc.add_note(f'cleanup incompleto em {stage}: {cleanup}')
    raise
```

A função `_publish_noreplace` chama a libc com `renameat2` e flag `RENAME_NOREPLACE`, usando caminhos no mesmo filesystem. O [manual Linux](https://man7.org/linux/man-pages/man2/rename.2.html) documenta a recusa de substituir um destino existente; o wrapper converte o errno em exceção Python, sem fallback. O teste sincroniza dois processos via barrier antes da syscall e exige exatamente uma publicação e uma rejeição, inclusive quando a árvore final está vazia. O lock local ou uma checagem `exists()` não seriam equivalentes.

O limite de 64 KiB é tamanho de bloco de cópia, não tamanho máximo do upload. `fsync` dos arquivos não garante durabilidade do rename depois de queda de energia: falta sincronização dos diretórios e protocolo de recovery. O conteúdo publicado também não se torna imutável por magia. A limpeza do staging é best effort e, se falhar, a exceção original carrega uma nota; uma rotina operacional deve investigar eventuais resíduos. O diretório-pai é privado e não deve ser mutável por um ator hostil.

### 3. Executar e verificar comportamento adversarial

No terminal A, dentro do diretório do lab:

```bash
python3 --version
python3 -m unittest discover -v
```

Saída esperada, sem inventar benchmark: **15 testes** terminando em `OK`. Incluem quota de diretórios implícitos e profundidade, colisões arquivo/pasta nas duas ordens, rejeição a compressão/PAX/tipos especiais, checksum/truncamento/terminador, snapshot consistente após a validação, falha de fsync injetada e corrida real entre dois processos por um destino vazio. Os testes antigos de travessia, links, duplicação e conteúdo preservado continuam.

Alternativa Docker, com dois terminais se quiser acompanhar runner:

```bash
# Terminal A — prepara e verifica o container de teste
docker compose config
docker compose up -d --wait
docker compose ps
# Terminal B — roda assertions reais em diretórios temporários
docker compose run --rm tester python -m unittest discover -v
# Terminal A — observa logs e remove o ambiente
docker compose logs --no-color tester
docker compose down --volumes --remove-orphans
```

O caso `../escaped.txt` é uma entrada de teste **inofensiva e local**. A assertion exige exceção e ausência de `published`; ela não grava fora da raiz nem invoca o pacote vulnerável. Um caso de symlink é recusado independentemente do alvo. O teste de duplicação e o cenário de destino preexistente verificam que o import não substitui arquivos anteriores; as quotas forçam falha antes de publicar o destino. Para validar a corrida, os dois processos usam uma barrier no instante da publicação, sem trocar a syscall por mock.

### Falha operacional e como investigar

Se `unittest` apresentar `ModuleNotFoundError`, confirme que você está dentro do diretório do laboratório e que `python3 --version` é compatível. Se o volume Docker não montar, rode `docker compose config` e inspecione o caminho de trabalho. Se `renameat2` falhar com `EXDEV`, o staging e o diretório final não estão no mesmo filesystem; **não** substitua por cópia direta sem reavaliar atomicidade. Erros de syscall não suportada, como ENOSYS/EINVAL/EOPNOTSUPP, exigem um filesystem/ambiente compatível, nunca fallback para rename comum.

Em produção, isole a extração em usuário sem privilégios e filesystem próprio, limite CPU/disco, gere destinos únicos, registre `sha256` do upload, e só faça referência ao conteúdo no banco depois da validação. Para crash recovery, uma rotina varreria `.tar-stage-*` expirados com salvaguardas para uploads ativos; não incluímos remoção automática de staging em execução neste recorte.

### Exercícios de extensão

1. Adicione uma verificação de arquivos case-insensitive e testes para `A.txt` / `a.txt`.
2. Implemente um manifest com checksums por membro e verifique antes de publicar.
3. Compare a publicação no-replace com um namespace exclusivo atrelado a uma transação de banco. Estenda os testes para crash/recovery e garanta que o janitor não remova os stagings ativos.
4. Compare o nosso subconjunto estrito ao `tarfile` com `filter="data"`, documentando funcionalidade que cada opção aceita ou rejeita.

### Referências e rastreabilidade

- [CERT-In — CIVN-2026-0613, 16/12/2026](https://www.cert-in.org.in/s2cMainServlet?VLCODE=CIVN-2026-0613&pageid=PUBVLNOTES01), nota do CVE.
- [Fastcore — issue #974](https://github.com/AnswerDotAI/fastcore/issues/974) e [PR #973](https://github.com/AnswerDotAI/fastcore/pull/973), discussão de origem e correção proposta.
- [Linux — rename(2)](https://man7.org/linux/man-pages/man2/rename.2.html), semântica no-replace e suporte de filesystem.
- [Tenable — registro CVE](https://www.tenable.com/cve/CVE-2026-65320) e [Phoenix Security](https://phoenix.security/fastcore-tar-slip-cve-2026-65320/), referências verificadas em 28/12; os intervalos publicados não são declaração de versão corrigida.
- [Python — tarfile extraction filters](https://docs.python.org/3/library/tarfile.html#extraction-filters), semântica e limites documentados.
- [BleepingComputer, 14/12/2026](https://www.bleepingcomputer.com/news/security/critical-python-fastcore-flaw-unpatched-5-months-after-disclosure/), investigação independente, intervalo de versões e ausência de ataques confirmados até a publicação.
