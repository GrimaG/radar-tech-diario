# Laboratório — extração USTAR sob política de confiança zero

## Escopo
Implementação independente de ingestão de USTAR POSIX básico, não comprimido, exclusivamente arquivos regulares e pastas. Não é patch do fastcore nem reproduz um exploit contra terceiros. A entrada é um upload concluído e o diretório-pai pertence ao serviço confiável. A garantia é publicação no-replace por destino, não imutabilidade ou durabilidade após crash.

## Ambiente
- Linux, glibc e filesystem compatível com [renameat2(RENAME_NOREPLACE)](https://man7.org/linux/man-pages/man2/rename.2.html).
- [Python 3.12+](https://www.python.org/downloads/), somente stdlib; [tarfile](https://docs.python.org/3/library/tarfile.html), [unittest](https://docs.python.org/3/library/unittest.html).
- Para macOS/Windows ou reproduzir o CI, [Docker](https://docs.docker.com/get-docker/) e [Compose v2](https://docs.docker.com/compose/install/). Imagem `python:3.12.12-slim`. Os testes criam arquivos reais no diretório temporário do container.

## Arquivos
- `safe_extract.py`: snapshot limitado, scanner USTAR, quotas, staging e syscall no-replace.
- `test_safe_extract.py`: 15 testes com diretórios temporários, incluindo disputa entre processos reais.
- `compose.yaml` / `ci.sh`: runner de testes sem dependências externas.

## Reproduzir
Na raiz do lab:
```bash
python3 --version
python3 -m unittest discover -v
# Alternativa Docker:
docker compose config
docker compose up -d --wait
docker compose ps
docker compose run --rm tester python -m unittest discover -v
docker compose logs --no-color tester
docker compose down --volumes --remove-orphans
```
Resultado esperado: **15 testes**, `OK`. `bash ci.sh` também executa a suíte com Docker.

## Contrato e falhas
`unpack_data(archive, destination, *, max_files=2000, max_total_bytes=128*1024*1024, max_members=4000, max_nodes=6000, max_depth=16, max_archive_bytes=160*1024*1024)` retorna (arquivos, bytes escritos). As quotas são inteiros não negativos.
1. Snapshot privado: arquivo regular somente, sem seguir symlink, bytes físicos limitados; origem deve estar concluída. Mudança posterior do upload não muda o snapshot.
2. Scanner examina 512 bytes de cabeçalho, checksum, tipo, tamanho, alinhamento, terminador e padding final; não interpreta PAX/GNU, sparse ou compressão. Verifica componentes ASCII e profundidade, duplicatas e conflitos arquivo/diretório, nós implícitos e bytes.
3. Cria staging privado e copia do snapshot em blocos de 64 KiB, modo exclusivo e fsync de arquivos. Publica com syscall atômica no-replace. Dois processos disputando destino vazio têm exatamente um vencedor. Sem fallback para rename comum.
4. Falhas de I/O são propagadas; cleanup é best effort e uma nota na exceção informa eventual resíduo. Retentativa deve usar mesma política; destino já existente é erro, não sobrescrita.
5. Limites: 160 MiB de snapshot + até 128 MiB de payload por tentativa, além de metadados/nós. Limites agregados de CPU/disco, deadlines, permissões mínimas e retenção são responsabilidade do serviço. Não há fsync de diretórios nem recovery de crash; um janitor precisa evitar uploads ativos. Não suportamos produtores modificando o upload durante captura, escritores hostis no diretório-pai, Windows nativo ou filesystem que não implemente no-replace.

## Artigo
[Versão para revisão editorial](../../2026-12-16-fastcore-tar-traversal.md). Os resultados do CI não são benchmark nem garantia de segurança de qualquer versão da dependência.
