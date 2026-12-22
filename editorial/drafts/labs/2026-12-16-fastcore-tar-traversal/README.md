# Laboratório — extração TAR sob política de confiança zero

## Escopo
O projeto demonstra uma implementação **independente** e restritiva para pacotes TAR compostos exclusivamente por arquivos regulares e diretórios. Não é um patch do pacote fastcore, nem reproduz um exploit real contra terceiros. Os arquivos hostis são criados localmente pelos testes e não são executados.

## Ambiente
- Python 3.12+ ([downloads](https://www.python.org/downloads/); [tarfile](https://docs.python.org/3/library/tarfile.html), [unittest](https://docs.python.org/3/library/unittest.html)), sem pip: todas as dependências são stdlib.
- Opcional para reproduzir o CI: Docker e Docker Compose v2 ([instalação oficial](https://docs.docker.com/compose/install/)); imagem do runtime **python:3.12.12-slim**. Git opcional para clonar o repositório.

## Estrutura
- safe_extract.py: política, quotas, staging privado, streaming e publicação.
- test_safe_extract.py: entradas benignas/hostis, quota, duplicação, atomicidade visível e anti-overwrite.
- compose.yaml / ci.sh: runner descartável de teste, **não** é um sistema distribuído.

## Reproduzir
Na raiz deste diretório:

```bash
python3 --version
python3 -m unittest discover -v
# OU, com Docker:
docker compose config
docker compose up -d --wait
docker compose run --rm tester python -m unittest discover -v
docker compose down --volumes --remove-orphans
```

Resultado esperado, não benchmark: **8 testes** e `OK`. Também é possível executar `bash ci.sh` depois de instalar Docker.

## Invariantes e falhas
1. Nenhum nome absoluto, `..`, symlink, hardlink, device ou tipo fora da allowlist chega à escrita.
2. Até 4.000 membros (incluindo diretórios), 2.000 arquivos e soma de bytes declarados são validadas antes de alocar o staging. Bytes efetivos são contados novamente durante a cópia.
3. Um diretório temporário privado recebe a árvore inteira. Só após finalização ocorre o rename para o destino final; exceções removem staging. O destino preexistente é recusado.
4. Os testes incluem quota de diretórios, hardlinks, falha de fsync injetada após escrita real e TAR misto válido+hostil; não deve restar diretório final.
5. Cuidado: `os.rename()` não fornece `RENAME_NOREPLACE` universal. O exemplo **pressupõe diretório-pai privado sem escritores concorrentes**; um serviço multi-tenant precisaria de namespace isolado por upload, lock interprocesso ou syscall com semântica no-replace, fsync do diretório e medidas contra quotas de descompressão/CPU. `tarfile` ainda deve ser executado em ambiente com permissões mínimas.

## Relação com o artigo
[Versão para revisão editorial](../../2026-12-16-fastcore-tar-traversal.md). A matéria distingue CVE divulgado de demonstração genérica de controle de paths. Não use esta implementação como drop-in em produção sem auditoria de threat model e testes de concorrência entre processos.
