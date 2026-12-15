---
title: "Como processar milhões de endpoints sem estourar a memória: a arquitetura da Datadog"
description: "Um laboratório de paginação por cursor, streaming, backpressure e classificação de segurança com memória limitada."
category: "Engenharia de Software"
date: "2026-12-15"
minutes: 13
tags: ["Datadog","Streaming","gRPC","SQL","Python","Performance","Segurança"]
cover: "/images/2026-12-15-datadog-streaming-memoria-limitada-cover.svg"
coverAlt: "Processamento em duas fases, fail sets limitados e emissão de PASS apenas com escopo e evidência suficientes."
draft: false
reviewed: true
---

## Laboratório integrado avançado

> **Validação:** projeto novo, execução Docker end-to-end ainda pendente. Os outputs são esperados, não resultados medidos. Ambiente local, sem credenciais reais.

Instale [Docker Compose](https://docs.docker.com/compose/install/); [gRPC Python](https://grpc.io/docs/languages/python/quickstart/), [Psycopg](https://www.psycopg.org/psycopg3/docs/) e [PostgreSQL](https://www.postgresql.org/docs/16/). O Dockerfile instala as libs fixadas e gera stubs. Projeto inspirado no problema de engenharia, não réplica do código proprietário da Datadog.

1. schema.sql gera 100000 endpoints e tabela de findings. PASS exige evidência positiva explícita; ausência de FAIL não basta.
2. scan.proto define server-streaming. source.py busca páginas por índice, libera conexão antes do yield, gRPC transporta os lotes.
3. processor.py mantém apenas uma página, confirma cada batch em transação SQL e recupera cursor do sink. Advisory lock por run_id impede dois workers simultâneos para o mesmo run. O universo é estático; em produção use snapshot ou watermark para dados mutáveis.
```bash
docker compose config
docker compose up -d --build
docker compose ps
docker compose run --rm processor
docker compose logs source
docker compose exec db psql -U lab -d lab -c "select status,count(*) from findings where run_id='demo' group by status"
docker compose run --rm processor
```
Esperado: 100000 linhas; FAIL 14285, UNKNOWN 7793, PASS 77922. O segundo run não duplica. Compare PAGE_SIZE=100 e PAGE_SIZE=1000 em runs independentes: `docker compose run --rm -e RUN_ID=small -e PAGE_SIZE=100 processor`. O heap medido por tracemalloc não é RSS. Interrompa um run com DELAY=0.1 e repita com o mesmo RUN_ID; o cursor retoma o último batch confirmado. Pare source e observe falha de RPC; reinicie e retome. Não há retry automático, TLS, HA ou benchmark comparável ao artigo original. `docker compose down -v` destrói os dados locais.


[Projeto completo](https://github.com/GrimaG/radar-tech-diario/tree/main/labs/2026-12-15-datadog-streaming-memoria-limitada); execute `cd labs/2026-12-15-datadog-streaming-memoria-limitada` na raiz do clone.

### Docker Compose

```yaml
services:
  db:
    image: postgres:16-alpine
    environment: {POSTGRES_USER: lab, POSTGRES_PASSWORD: local-only, POSTGRES_DB: lab}
    volumes:
      - db-data:/var/lib/postgresql/data
      - ./schema.sql:/docker-entrypoint-initdb.d/01-schema.sql:ro
    healthcheck:
      test: ["CMD-SHELL","pg_isready -U lab -d lab"]
      interval: 3s
      timeout: 3s
      retries: 30
  source:
    build: .
    command: ["python","source.py"]
    depends_on:
      db: {condition: service_healthy}
    healthcheck:
      test: ["CMD","python","-c","import grpc; grpc.channel_ready_future(grpc.insecure_channel('localhost:50051')).result(timeout=2)"]
      interval: 3s
      timeout: 4s
      retries: 20
  processor:
    build: .
    command: ["python","processor.py"]
    environment: {RUN_ID: demo, PAGE_SIZE: "500"}
    profiles: ["tools"]
    depends_on:
      db: {condition: service_healthy}
      source: {condition: service_healthy}
volumes:
  db-data:
```

### Implementação central

```python
import os,time,tracemalloc
import grpc,psycopg
import scan_pb2 as pb
import scan_pb2_grpc as rpc
run=os.getenv("RUN_ID","demo")
size=int(os.getenv("PAGE_SIZE","500"))
delay=float(os.getenv("DELAY","0"))
tracemalloc.start()
t0=time.monotonic()
with psycopg.connect("postgresql://lab:local-only@db/lab",autocommit=True) as db,grpc.insecure_channel("source:50051") as channel:
    # O lock por sessão impede dois processors no mesmo run_id.
    db.execute("SELECT pg_advisory_lock(hashtextextended(%s,0))",(run,))
    cursor=db.execute("SELECT coalesce(max(endpoint_id),0) FROM findings WHERE run_id=%s",(run,)).fetchone()[0]
    for page in rpc.ScannerStub(channel).Read(pb.Request(cursor=cursor,page_size=size),timeout=600):
        if not page.endpoints or page.next_cursor!=page.endpoints[-1].id: raise RuntimeError("invalid page")
        rows=[]
        for e in page.endpoints:
            if e.id<=cursor: raise RuntimeError("unordered page")
            cursor=e.id
            rows.append((run,e.id,e.evidence if e.evidence in ("PASS","FAIL") else "UNKNOWN"))
        with db.transaction():
            with db.cursor() as cur:
                cur.executemany("INSERT INTO findings VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",rows)
        if delay: time.sleep(delay)
    counts=dict(db.execute("SELECT status,count(*) FROM findings WHERE run_id=%s GROUP BY status",(run,)).fetchall())
    print(counts,"heap_peak_bytes",tracemalloc.get_traced_memory()[1],"seconds",time.monotonic()-t0)
    assert counts=={"FAIL":14285,"UNKNOWN":7793,"PASS":77922},counts
```

### Arquivos do projeto

- [Dockerfile](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/2026-12-15-datadog-streaming-memoria-limitada/Dockerfile)
- [requirements.txt](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/2026-12-15-datadog-streaming-memoria-limitada/requirements.txt)
- [compose.yaml](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/2026-12-15-datadog-streaming-memoria-limitada/compose.yaml)
- [schema.sql](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/2026-12-15-datadog-streaming-memoria-limitada/schema.sql)
- [scan.proto](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/2026-12-15-datadog-streaming-memoria-limitada/scan.proto)
- [source.py](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/2026-12-15-datadog-streaming-memoria-limitada/source.py)
- [processor.py](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/2026-12-15-datadog-streaming-memoria-limitada/processor.py)

---

## Contexto e exemplos complementares


## A notícia e o problema de engenharia

Em 14 de dezembro de 2026, o [blog de engenharia da Datadog](https://www.datadoghq.com/blog/engineering/scaling-api-security-findings-with-streaming-and-bounded-memory/) detalhou uma mudança no processamento de resultados de segurança de APIs. A equipe precisava registrar não apenas violações, mas também avaliações bem-sucedidas. O processamento dessas avaliações passou a utilizar aproximadamente 150 MB de pico tanto para catálogos de 50 mil quanto de dois milhões de endpoints, segundo os experimentos descritos pela empresa. Uma [cobertura externa publicada no mesmo dia](https://reveneau.com/ainews/datadog-api-security-pipeline-streaming-150-mb-bounded-memory) repercute esse resultado, mas não constitui uma reprodução independente do benchmark.

Nesta aula vamos investigar por que guardar uma coleção inteira pode se tornar o gargalo de um sistema, como substituir essa coleção por páginas de tamanho controlado, como preservar o significado de um resultado de segurança e como medir o custo da solução. O laboratório utiliza Python 3.11+ e SQLite, sem dependências ou serviços pagos. Ele é uma implementação didática independente, não uma reprodução do código interno da empresa.

## 1. O que muda quando começamos a registrar sucessos?

Uma API de comércio eletrônico pode ter rotas para consultar pedidos, cadastrar produtos ou autenticar usuários. Um catálogo de endpoints registra essas operações. Uma regra de segurança pode perguntar se determinada rota protegida exige autenticação. O resultado não é necessariamente binário: existe uma terceira possibilidade, a regra não se aplica ao endpoint.

| Endpoint | Regra aplicável? | Violação? | Resultado |
|---|---|---|---|
| GET /health | Não | — | Não aplicável |
| GET /orders | Sim | Não | PASS |
| GET /admin | Sim | Sim | FAIL |

Se há N endpoints e R regras, avaliar toda combinação pode demandar até N × R decisões. Registrar apenas falhas pode produzir poucos registros. Registrar sucessos também aproxima a saída do tamanho do universo avaliado. Não basta adicionar um booleano à resposta: é necessário repensar o fluxo de dados, a capacidade de armazenamento e as definições de correção.

Considere dois milhões de registros de 500 bytes cada. Só os dados brutos ocupariam aproximadamente 1 GB decimal, sem contar objetos da linguagem, índices, buffers e serialização. O exemplo é uma estimativa ilustrativa, não uma medição do sistema da Datadog.

## 2. Streaming não é sinônimo de memória limitada

Streaming significa produzir ou consumir resultados incrementalmente. Em um RPC unary, o cliente recebe uma única resposta. No server streaming, recebe uma sequência de mensagens pela mesma chamada. Isso permite segmentar uma resposta grande, mas não garante por si só memória constante: se o consumidor acumular todas as mensagens em uma lista, o problema retorna.

Uma aproximação para o consumo de memória de aplicação é:

**M = M_base + B × S + Q × P + M_estado**

B é o máximo de elementos por lote, S é o tamanho de cada elemento, Q é a quantidade máxima de mensagens em espera, P é o tamanho de cada mensagem e M_estado representa estruturas auxiliares. Se cada termo é limitado independentemente de N, o pico de memória pode deixar de crescer linearmente com o catálogo. Isso não elimina o custo de percorrer N registros, nem o armazenamento dos resultados.

![Processamento em duas fases, fail sets limitados e emissão de PASS apenas com escopo e evidência suficientes.](/radar-tech-diario/images/2026-12-15-datadog-streaming-memoria-limitada-flow.svg)

*Diagrama original de estudo. Referência conceitual: [documentação ou publicação técnica](https://www.datadoghq.com/blog/engineering/scaling-api-security-findings-with-streaming-and-bounded-memory/). Não é uma figura oficial.*

A arquitetura deve estabelecer limites em todas as fronteiras: consulta ao banco, serialização, fila intermediária, concorrência e persistência. Se o banco fica lento, o produtor deve esperar ou reduzir sua velocidade, em vez de acumular trabalho indefinidamente. Essa propriedade é chamada de backpressure.

## 3. A arquitetura real e o que o laboratório simplifica

O caso da Datadog não usa a paginação SQL deste laboratório: a solução descrita substituiu RPCs unary por streaming de servidor, com blocos de cerca de mil endpoints. O processamento de resultados é realizado em etapas: primeiro são registrados os FAIL e mantidas identificações compactas em uma estrutura limitada por regra; depois são avaliados os candidatos a PASS. Se o limite de falhas de uma regra for atingido e o conjunto ficar incompleto, o sistema não emite PASS para ela naquele ciclo. Esse comportamento conservador evita afirmar conformidade por falta de informação.

Também é importante separar dados fora de escopo de dados desconhecidos: se não há evidência suficiente, não se deve emitir PASS. O laboratório abaixo simplifica a classificação, fornecendo diretamente os indicadores de escopo e violação. Ele demonstra o padrão de memória limitada, não o algoritmo interno da empresa. Consulte a [fonte primária](https://www.datadoghq.com/blog/engineering/scaling-api-security-findings-with-streaming-and-bounded-memory/) para os detalhes.

## 4. Por que paginação por cursor?

Uma consulta com LIMIT 1000 OFFSET 1000000 pode exigir que o banco atravesse muitos registros antes de devolver a página. O custo exato depende do banco, do plano e dos índices. Em vez disso, podemos usar uma chave ordenada:

```sql
SELECT id, scope, violation
FROM endpoints
WHERE id > ?
ORDER BY id
LIMIT ?;
```

O último ID confirmado é o cursor. O índice da chave primária permite ao banco localizar a posição de retomada sem depender do número de páginas anteriores. A ordenação deve ser determinística; se a coluna não for única, use uma chave composta com desempate.

Atenção: a paginação por cursor não cria automaticamente um snapshot consistente. Se os dados forem alterados durante o scan, registros antigos podem mudar depois de serem lidos. Para auditorias que exigem uma visão temporal coerente, considere isolamento de snapshot, uma geração imutável de inventário ou uma estratégia incremental baseada em versões. O laboratório usa dados fixos.

## Ambiente e instalação

Antes de começar, veja [Concorrência](/radar-tech-diario/artigos/fundamentos-01-concorrencia/), [ACID](/radar-tech-diario/artigos/fundamentos-02-acid/) e [Eventos na Netflix](/radar-tech-diario/artigos/fundamentos-05-netflix-eventos/).

- Runtime: Python 3.11 ou superior — [download e instruções oficiais](https://www.python.org/downloads/).
- Bibliotecas: [sqlite3](https://docs.python.org/3/library/sqlite3.html), [tracemalloc](https://docs.python.org/3/library/tracemalloc.html), [contextlib](https://docs.python.org/3/library/contextlib.html). São módulos da biblioteca padrão: não execute pip install.
- Verifique a instalação: python3 --version no macOS/Linux ou py -3 --version no Windows; valide SQLite com python3 -c "import sqlite3; print(sqlite3.sqlite_version)" (substitua python3 por py -3 no Windows).
- Execute os exemplos em uma pasta de teste, usando python3 NOME.py ou py -3 NOME.py, conforme seu sistema. Se o comando não existir, confira a instalação e o PATH. Não é necessário criar conta na AWS ou Datadog.

## 5. Laboratório reproduzível

Crie um diretório vazio e salve o código abaixo como lab.py. Não é necessário instalar bibliotecas. O banco é criado em memória para simplificar o exercício; em produção o inventário pode ocupar disco ou estar em outro serviço.

```bash
mkdir streaming-lab
cd streaming-lab
python --version
# Salve o código a seguir em lab.py
python lab.py
```

```python
import sqlite3
import tracemalloc
from contextlib import closing

def run(n, batch=1000):
    with closing(sqlite3.connect(':memory:')) as db:
        db.execute('CREATE TABLE endpoints('
                   'id INTEGER PRIMARY KEY, '
                   'scope INTEGER, violation INTEGER)')
        db.executemany(
            'INSERT INTO endpoints VALUES(?,?,?)',
            ((i, int(i%4!=0), int(i%10==0))
             for i in range(1,n+1)))
        db.execute('CREATE TABLE findings('
                   'id INTEGER PRIMARY KEY, status TEXT NOT NULL)')
        tracemalloc.start()
        last = 0
        while True:
            rows = db.execute(
                'SELECT id,scope,violation FROM endpoints '
                'WHERE id>? ORDER BY id LIMIT ?',
                (last,batch)).fetchall()
            if not rows:
                break
            with db:
                db.executemany(
                    'INSERT INTO findings VALUES(?,?) '
                    'ON CONFLICT(id) DO UPDATE SET '
                    'status=excluded.status',
                    ((i,'FAIL' if v else 'PASS')
                     for i,s,v in rows if s))
            last = rows[-1][0]
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        result = dict(db.execute(
            'SELECT status,count(*) FROM findings GROUP BY status'))
        assert sum(result.values()) == n-n//4
        return result, peak

for n in (10000,100000):
    print(n,run(n))
```

### Passo 1 — Criar o universo de avaliação

A expressão i%4!=0 torna aplicáveis três de cada quatro entradas. A expressão i%10==0 marca uma violação sintética. Os dados não são evidências de vulnerabilidades reais: servem apenas para produzir um resultado conhecido.

### Passo 2 — Buscar apenas uma página

fetchall não é inerentemente ruim: aqui a consulta já limita a resposta a mil registros. O problema seria chamar fetchall sobre uma consulta sem limite. A variável rows é substituída a cada página; não há uma lista global de endpoints.

### Passo 3 — Registrar resultados incrementalmente

O comando UPSERT usa a chave primária como identidade do resultado. Repetir uma mesma página de dados imutáveis substitui os mesmos registros em vez de inserir duplicatas. O bloco with db delimita uma transação: uma falha durante a gravação não deve deixar metade daquele lote comprometida. O cursor só é atualizado depois do bloco.

### Passo 4 — Interpretar os testes

Para 10 mil entradas, o resultado esperado é 500 FAIL e 7 mil PASS. Para 100 mil, são 5 mil FAIL e 70 mil PASS. Os demais registros estão fora do escopo. Os números de pico retornados por tracemalloc variam entre ambientes; a métrica mede alocações rastreadas de Python, não todo o RSS, nem a memória nativa do SQLite. O banco e a tabela de saída crescem com o número de elementos, mesmo que a lista de trabalho permaneça pequena.

## 6. Tornando o processamento robusto

O código didático não persiste seu cursor entre processos. Uma implementação de produção pode manter uma tabela de progresso por tenant, regra e geração do inventário. A transação deve gravar resultados e cursor juntos, com a mesma conexão:

```sql
BEGIN;
-- Inserir ou atualizar os resultados da página
UPDATE scan_progress
SET last_id = :new_cursor
WHERE scan_id = :scan_id
  AND last_id = :expected_cursor;
-- Exigir exatamente uma linha alterada; caso contrário, rollback.
COMMIT;
```

O teste da quantidade de linhas implementa compare-and-set (CAS), impedindo que um worker com cursor desatualizado confirme o progresso de outro. A instrução é pseudocódigo SQL com parâmetros simbólicos; a aplicação deve verificar a contagem e executar rollback se o CAS falhar. Outra abordagem usa lock de linha em um banco com suporte adequado. Se a saída estiver em serviço externo, uma transação local não basta: considere outbox transacional, chaves idempotentes e reconciliação.

Além disso, o esquema do laboratório não remove resultados que se tornaram fora de escopo. Para dados mutáveis, grave uma versão de avaliação, expire resultados de gerações antigas ou represente explicitamente a mudança de aplicabilidade.

## 7. Backpressure e paralelismo

Um produtor rápido pode produzir 20 mil registros por segundo enquanto um consumidor persiste 5 mil. Sem limite, a fila aumenta 15 mil registros por segundo. Em um minuto seriam 900 mil registros pendentes. Uma fila com capacidade finita obriga o produtor a desacelerar quando está cheia.

Se cada worker mantém dois lotes de mil registros e há oito workers, o limite de trabalho em trânsito é aproximadamente 16 mil registros, além de outros buffers. Aumentar workers pode melhorar throughput, mas também aumenta a memória e a pressão sobre o banco. Meça antes de ajustar.

Em gRPC, o controle de fluxo do transporte ajuda a regular mensagens em trânsito. Ele não substitui o controle de filas e o dimensionamento da aplicação. Defina tamanhos máximos de mensagem e de lote com base em bytes, não apenas na quantidade de registros.

## 8. Observabilidade e critérios de aprovação

Meça duração total, registros por segundo, p95 da gravação de lote, pico de RSS, tamanho da fila e falhas de persistência. Um benchmark confiável mantém constantes a versão de runtime, o conjunto de regras e a distribuição dos dados. Use o mesmo ambiente para comparar um baseline que materializa tudo e a implementação paginada. Nunca converta os números do laboratório em uma promessa de desempenho de produção.

Exercícios:

1. Compare batch=100, 1000 e 5000, registrando pico e duração. Explique por que o menor lote pode não ser o mais rápido.
2. Injete uma exceção no meio de uma transação e verifique que o cursor persistente não avança.
3. Acrescente uma regra diferente de autenticação e modele a identidade como (tenant, rule, endpoint, generation). Explique por que um ID de endpoint sozinho não é suficiente.
4. Implemente uma fila de tamanho máximo e faça o consumidor ficar artificialmente lento. Observe como o produtor bloqueia, sem crescimento ilimitado de memória.

Pista: para o segundo exercício, crie uma tabela de cursor e atualize-a na mesma transação dos findings. Para o quarto, queue.Queue(maxsize=2) em Python já oferece bloqueio do produtor quando cheia. Uma fila ilimitada não é uma solução.

## Resultado de validação do laboratório

O algoritmo de paginação e classificação foi executado localmente com 10 mil e 100 mil entradas sintéticas. Os totais obtidos foram, respectivamente, 500 FAIL / 7.000 PASS e 5.000 FAIL / 70.000 PASS. Não foi realizado um benchmark do serviço real da Datadog. Para medir memória do processo inteiro, use RSS e um banco em arquivo ou remoto; tracemalloc não mede alocações nativas do SQLite.

## Referências

- [Datadog Engineering — artigo original, 14/12/2026](https://www.datadoghq.com/blog/engineering/scaling-api-security-findings-with-streaming-and-bounded-memory/)
- [Reveneau — cobertura externa, 14/12/2026](https://reveneau.com/ainews/datadog-api-security-pipeline-streaming-150-mb-bounded-memory)
- [SQLite — documentação de UPSERT](https://www.sqlite.org/lang_upsert.html)
- [gRPC — controle de fluxo](https://grpc.io/docs/guides/flow-control/)

As figuras são esquemas originais de ensino inspirados no fluxo descrito no artigo técnico; não são diagramas oficiais da Datadog.
