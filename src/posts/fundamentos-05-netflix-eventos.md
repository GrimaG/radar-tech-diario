---
title: "Arquitetura orientada a eventos na Netflix: Kafka, Flink e Data Mesh"
description: "Estude os pipelines reais publicados pela Netflix e construa um mini processador de eventos com replay e deduplicação."
category: "Fundamentos"
date: "2026-12-15"
minutes: 7
tags: ["Netflix","Kafka","Apache Flink","Streaming","Eventos","Sistemas Distribuídos","Idempotência"]
cover: "/images/fundamentos-05-netflix-eventos-cover.svg"
coverAlt: "Reconstrução do RDG descrito pela Netflix: API Gateway, Kafka, Flink e Data Mesh."
foundationOrder: 5
draft: false
reviewed: true
---

## Pipeline real de eventos: API Gateway → Producer → Kafka → Consumer → PostgreSQL

> **Status da edição:** laboratório integrado novo, disponibilizado para estudo. A execução Docker end-to-end ainda não foi realizada; os outputs abaixo são esperados, não resultados medidos. Use somente em ambiente local.

Arquitetura didática inspirada em pipelines Netflix, não réplica de RDG/Data Mesh. Nginx recebe HTTP e encaminha para API Python; Kafka real entrega eventos particionados por perfil; consumer atualiza uma projeção PostgreSQL. Flink não está incluído nesta etapa: o consumer implementa somente projeção e deduplicação, não checkpoints distribuídos, event-time ou watermarks.

## Instalação e fluxo

Instale [Docker Compose](https://docs.docker.com/compose/install/). Imagens e dependências estão no compose e requirements. [Kafka 3.9](https://kafka.apache.org/39/getting-started/quickstart/), [confluent-kafka](https://docs.confluent.io/platform/current/clients/confluent-kafka-python/html/index.html), [Psycopg](https://www.psycopg.org/psycopg3/docs/), [Flask](https://flask.palletsprojects.com/), [Nginx](https://nginx.org/en/docs/).

1. Leia compose.yaml: kafka inicia, topics provisiona três partitions, db inicializa schema, api/consumer conectam aos serviços, gateway expõe 8080.
2. Leia api.py: a API valida o evento e só responde 202 após confirmação do broker. O cliente controla event_id.
3. Leia consumer.py: a transação grava event_id e incrementa a projeção somente na primeira entrega. O offset só é confirmado depois do commit SQL.
4. Execute em terminais separados:

```bash
docker compose config
docker compose up -d --build
docker compose ps
docker compose logs -f consumer
```
Em outro terminal:
```bash
docker compose run --rm smoke
docker compose exec db psql -U lab -d lab -c 'select * from projection;'
docker compose exec kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server kafka:9092 --describe --group projection-v1
```
Esperado: smoke confirma soma +1 apesar de duas entregas. Kafka pode mostrar dois offsets consumidos; banco tem uma alteração lógica.
5. Falha parcial: pare consumer, envie eventos com smoke (não use smoke enquanto consumer parado, pois ele espera a projeção), use curl abaixo, depois reinicie:
```bash
docker compose stop consumer
curl -i -X POST http://localhost:8080/events -H 'Content-Type: application/json' -d '{"event_id":"failure-demo","profile":"demo","seconds":15}'
docker compose start consumer
docker compose logs -f consumer
```
Repita o mesmo curl; o total só cresce uma vez por event_id. Para replay controlado, pare consumer e use outro consumer group com uma tabela de projeção separada; resetar somente offsets sem limpar a deduplicação não reconstrói a projeção.
6. `docker compose down -v` remove dados locais (destrutivo).

## Trade-offs

At-least-once no transporte, efeito idempotente no banco; não é exactly-once global. Uma falha entre commit e offset provoca redelivery segura. Uma resposta HTTP perdida pode gerar nova publicação; reutilize event_id. Eventos conflitantes com mesmo ID são erro de contrato (o exemplo não implementa DLQ); em produção valide fingerprint antes de aceitar e use uma outbox se a API também alterar estado transacional. Um único broker não prova HA; use múltiplos brokers e replicação em produção. Observe consumer lag, erros e latência de commit; não há benchmark medido.


### Código completo, arquivo por arquivo

[Abra o projeto no GitHub](https://github.com/GrimaG/radar-tech-diario/tree/main/labs/fundamentos-05-netflix-eventos). Na raiz do clone, execute `cd labs/fundamentos-05-netflix-eventos` antes dos comandos acima.

- [Dockerfile](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-05-netflix-eventos/Dockerfile)
- [requirements.txt](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-05-netflix-eventos/requirements.txt)
- [compose.yaml](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-05-netflix-eventos/compose.yaml)
- [nginx.conf](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-05-netflix-eventos/nginx.conf)
- [schema.sql](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-05-netflix-eventos/schema.sql)
- [api.py](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-05-netflix-eventos/api.py)
- [consumer.py](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-05-netflix-eventos/consumer.py)
- [smoke.py](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-05-netflix-eventos/smoke.py)

---

## Fundamentos e exemplos complementares


## 1. Por que a Netflix usa eventos?

Um sistema de streaming de vídeo precisa lidar com ações de usuários, mudanças de catálogo, telemetria e muitos consumidores internos. Uma chamada síncrona para cada consumidor acoplaria a experiência do cliente ao tempo e à disponibilidade de todos esses sistemas.

No [artigo sobre Real-Time Distributed Graph (RDG)](https://netflixtechblog.com/how-and-why-netflix-built-a-real-time-distributed-graph-part-1-ingesting-and-processing-data-80113e124acc), a Netflix descreve um pipeline em que ações dos membros chegam por um API Gateway, são registradas em tópicos Kafka e processadas por jobs Flink. Os processadores filtram, enriquecem e transformam eventos em entidades e relações para o grafo. É uma arquitetura de um caso de uso específico, não a descrição de todos os sistemas da empresa.

O [artigo Data Mesh de agosto de 2022](https://netflixtechblog.com/data-mesh-a-data-movement-and-processing-platform-netflix-1288bcab2873) explica uma plataforma que conecta processadores por tópicos Kafka e utiliza esquemas Avro. Keystone foi uma geração anterior de infraestrutura de processamento. O termo Data Mesh aqui identifica um produto interno, não implica que todo conceito organizacional de data mesh seja utilizado da mesma maneira.

![Reconstrução do RDG descrito pela Netflix: API Gateway, Kafka, Flink e Data Mesh.](/radar-tech-diario/images/fundamentos-05-netflix-eventos-flow.svg)

*Diagrama original de estudo. Referência conceitual: [documentação ou publicação técnica](https://netflixtechblog.com/how-and-why-netflix-built-a-real-time-distributed-graph-part-1-ingesting-and-processing-data-80113e124acc). Não é uma figura oficial.*

## 2. Conceitos fundamentais

Um **evento** descreve algo ocorrido, por exemplo VideoStarted. Um comando solicita uma ação, por exemplo StartVideo. Um log de eventos preserva registros por um período de retenção e permite leitura independente por consumidores.

Kafka organiza registros em tópicos e partições. Um produtor pode escolher uma chave para manter eventos de uma entidade na mesma partição. A ordem é garantida dentro de uma partição, não entre todas. Consumidores de um mesmo grupo compartilham partições; grupos diferentes podem ler o mesmo tópico independentemente. O progresso de leitura é representado por offsets por partição; em um consumer group, offsets confirmados são associados ao grupo.

Flink processa fluxos continuamente e pode manter estado, como contadores por usuário ou janelas de tempo. Event time é o instante representado pelo evento; processing time é o instante em que o processamento acontece. Dados podem chegar atrasados; watermarks ajudam a representar o progresso temporal estimado, mas exigem políticas explícitas para dados tardios.

O esquema estabelece o contrato da mensagem. Uma mudança de campo pode quebrar consumidores antigos; mantenha compatibilidade e políticas de evolução. CDC captura mudanças do banco e pode alimentar pipelines, mas uma mudança em uma linha não é necessariamente equivalente a um evento de domínio com significado de negócio.

## 3. Ambiente e instalação

Laboratório sem broker: [Python 3.11+](https://www.python.org/downloads/), módulos padrão [sqlite3](https://docs.python.org/3/library/sqlite3.html), json e pathlib, sem pip. Vamos modelar um log de eventos de uma única partição com JSON e uma projeção SQL. Não é Kafka nem Flink rodando de verdade.

Para avançar ao ambiente real, consulte os guias [Kafka Quickstart](https://kafka.apache.org/quickstart/) e [Flink Quickstart](https://flink.apache.org/what-is-flink/flink-operations/), além da [documentação Flink](https://nightlies.apache.org/flink/flink-docs-stable/). Siga os requisitos Java ou Docker específicos da versão instalada. A instalação desses serviços é opcional e não necessária para executar este código.

```bash
mkdir netflix-events-lab
cd netflix-events-lab
# Salve o código em lab.py
python3 lab.py
```

Windows: py -3 lab.py.

## 4. Laboratório: reconstruir uma projeção a partir de eventos

```python
import sqlite3, json
from contextlib import closing

events = [
    {"id":"e1","user":"u1","title":"serie-a","type":"VideoStarted"},
    {"id":"e2","user":"u2","title":"serie-a","type":"VideoStarted"},
    {"id":"e2","user":"u2","title":"serie-a","type":"VideoStarted"},
    {"id":"e3","user":"u1","title":"serie-b","type":"VideoStarted"},
]
with open("events.jsonl","w",encoding="utf-8") as f:
    for event in events:
        f.write(json.dumps(event)+"\n")

def consume(db, filename):
    with open(filename,encoding="utf-8") as f:
        for line in f:
            e=json.loads(line)
            if e["type"] != "VideoStarted":
                continue
            with db:
                c=db.execute("INSERT OR IGNORE INTO seen VALUES(?)",
                             (e["id"],))
                if c.rowcount:
                    db.execute(
                        "INSERT INTO views VALUES(?,1) "
                        "ON CONFLICT(title) DO UPDATE "
                        "SET count=count+1",(e["title"],))

with closing(sqlite3.connect(":memory:")) as db:
    db.executescript("""
    CREATE TABLE seen(id TEXT PRIMARY KEY);
    CREATE TABLE views(title TEXT PRIMARY KEY,count INTEGER);
    """)
    consume(db,"events.jsonl")
    consume(db,"events.jsonl")
    result=db.execute("SELECT * FROM views ORDER BY title").fetchall()
    assert result==[("serie-a",2),("serie-b",1)]
    print(result)
```

Saída esperada: [('serie-a', 2), ('serie-b', 1)]. O evento e2 aparece duas vezes no log e o log inteiro é processado novamente. A projeção permanece correta porque o registro de deduplicação e o incremento estão na mesma transação.

### Como esse exercício se relaciona com Kafka e Flink?

O arquivo JSONL representa um log local, sem replicação, retenção automática ou grupos de consumidores. A função consume representa um operador, sem particionamento ou checkpoints distribuídos. A tabela views representa uma visão materializada. A tabela seen implementa uma inbox simples; IDs devem ser estáveis e não podem identificar payloads diferentes. O laboratório pressupõe eventos confiáveis e imutáveis.

Em um pipeline real, o destino deve suportar escrita idempotente ou transacional. A confirmação do offset só deve ocorrer depois que o efeito relevante estiver durável. No Flink, checkpoints coordenam estado e posições das fontes, e a garantia ponta a ponta depende dos conectores.

## 5. Backpressure, replay e evolução

Se o consumidor processa 5 mil eventos por segundo e chegam 8 mil, o atraso cresce 3 mil por segundo. Aumentar partições e workers pode ajudar se as chaves estiverem bem distribuídas; uma chave extremamente popular pode se tornar um hotspot. O armazenamento e o destino precisam acompanhar o throughput.

Replay permite reconstruir projeções e corrigir erros, mas só enquanto os registros necessários existirem. Em uma reconstrução, use uma nova geração da projeção e troque os leitores após validar a consistência. Evite publicar efeitos irreversíveis novamente.

Arquitetura orientada a eventos não implica necessariamente event sourcing. Event sourcing usa o histórico de eventos como fonte de verdade do estado de negócio. Um sistema pode manter um banco relacional como fonte de verdade e emitir eventos para integração. CQRS, por sua vez, separa modelos de leitura e escrita; não exige event sourcing.

## Exercícios

- Acrescente um tipo VideoFinished e uma projeção separada.
- Simule uma falha entre registro de seen e incremento e confirme rollback.
- Divida eventos por hash de usuário e explique quais ordenações são preservadas.
- Compare publicação direta no broker com transactional outbox.
- Desenhe uma estratégia para alterar o esquema sem interromper consumidores antigos.

## Nota de validação

Deduplicação e replay da projeção reproduzidos em teste local equivalente; Kafka e Flink reais não foram executados. Os exemplos representam laboratórios locais, não validação de sistemas de produção.

## Referências

- [Netflix — RDG: ingestão e processamento](https://netflixtechblog.com/how-and-why-netflix-built-a-real-time-distributed-graph-part-1-ingesting-and-processing-data-80113e124acc)
- [Netflix — Data Mesh](https://netflixtechblog.com/data-mesh-a-data-movement-and-processing-platform-netflix-1288bcab2873)
- [Netflix — Keystone](https://netflixtechblog.com/keystone-real-time-stream-processing-platform-a3ee651812a)
- [Apache Kafka — documentação](https://kafka.apache.org/documentation/)
- [Apache Flink — processamento stateful](https://nightlies.apache.org/flink/flink-docs-stable/docs/concepts/stateful-stream-processing/)

O diagrama é uma reconstrução conceitual original da seção Ingestion and Processing e Processing Data with Apache Flink do [Netflix TechBlog (RDG, Part 1)](https://netflixtechblog.com/how-and-why-netflix-built-a-real-time-distributed-graph-part-1-ingesting-and-processing-data-80113e124acc). Ele representa os componentes e relações descritos no texto, não uma cópia da figura oficial.

Continue com o [estudo sobre Flink e checkpoints](/radar-tech-diario/artigos/2026-12-15-flink-blue-green-checkpoints/).
