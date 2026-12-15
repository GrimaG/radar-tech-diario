---
title: "Concorrência: threads, race conditions, locks e atomicidade"
description: "Entenda por que operações aparentemente simples falham quando executadas em paralelo e como proteger invariantes."
category: "Fundamentos"
date: "2026-12-15"
minutes: 6
tags: ["Concorrência","Python","Atomicidade","Threads","Sistemas Distribuídos","Engenharia de Software"]
cover: "/images/fundamentos-01-concorrencia-cover.svg"
coverAlt: "Comparação entre atualização perdida e região crítica protegida por lock."
foundationOrder: 1
draft: false
reviewed: true
---

## Concorrência entre processos: duas réplicas, clientes paralelos e locks no PostgreSQL

> **Status da edição:** laboratório integrado novo, disponibilizado para estudo. A execução Docker end-to-end ainda não foi realizada; os outputs abaixo são esperados, não resultados medidos. Use somente em ambiente local.

Este laboratório atende ACID, concorrência e idempotência. API HTTP com duas instâncias independentes, Nginx como load balancer, PostgreSQL 16 como fonte de verdade, client de teste separado. Não é serviço bancário real. Valores inteiros em centavos; credenciais locais sem uso externo.

Instale [Docker Compose](https://docs.docker.com/compose/install/); [PostgreSQL 16](https://www.postgresql.org/docs/16/transaction-iso.html), [Psycopg](https://www.psycopg.org/psycopg3/docs/), [Flask](https://flask.palletsprojects.com/), [Nginx](https://nginx.org/en/docs/). Docker instala libs via requirements.txt.

## Passo a passo
1. schema.sql estabelece saldo não negativo, identidade da requisição e ledger. compose.yaml inicia banco, dois processos de API e gateway.
2. api.py reserva request_id usando unique constraint, valida fingerprint e usa SELECT FOR UPDATE em ordem determinística nas duas contas; efeitos e resposta compartilham commit. Não use threading.Lock como proteção entre containers.
3. smoke.py dispara 20 requests concorrentes com mesma chave, testa chaves diferentes, conflito e saldo insuficiente. Cada chamada usa HTTP real, não mock.
```bash
docker compose config
docker compose up -d --build
docker compose ps
docker compose run --rm smoke
docker compose logs api1 api2
docker compose exec db psql -U lab -d lab -c 'select * from accounts order by id;'
docker compose exec db psql -U lab -d lab -c 'select * from transfers;'
```
Esperado em instalação limpa: 20 retries de uma transferência de 100 centavos geram uma única alteração; dez requisições distintas de 10 centavos geram dez alterações; a soma permanece 20000. O teste verifica delta, ledger, conflito e rejeição sem débito. Pode repetir sem reset: IDs são únicos; o smoke também transfere valores de volta ao final, exceto se falhar no meio.

## Falhas e trade-offs
Pare api1 e repita smoke; Nginx pode responder 502 transitório na primeira tentativa, então o client faz retry com a mesma chave. Reinicie db e confira durabilidade (volume persistente). Se uma conexão for perdida após commit, a resposta persistida permite repetir sem novo débito. Em READ COMMITTED, o lock e a constraint preservam invariantes; SERIALIZABLE exige retry de toda transação em SQLSTATE 40001. Uma ordem global de locks evita deadlock neste fluxo, mas não em código externo que ignore a ordem. Não há atomicidade entre serviços externos: adote outbox/saga se houver efeitos fora deste banco. Limites: sem auth, TLS ou HA, sem benchmark medido.
```bash
docker compose down -v
```


### Código completo, arquivo por arquivo

[Abra o projeto no GitHub](https://github.com/GrimaG/radar-tech-diario/tree/main/labs/fundamentos-02-acid). Na raiz do clone, execute `cd labs/fundamentos-02-acid` antes dos comandos acima.

- [Dockerfile](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-02-acid/Dockerfile)
- [requirements.txt](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-02-acid/requirements.txt)
- [compose.yaml](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-02-acid/compose.yaml)
- [nginx.conf](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-02-acid/nginx.conf)
- [schema.sql](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-02-acid/schema.sql)
- [api.py](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-02-acid/api.py)
- [smoke.py](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-02-acid/smoke.py)

---

## Fundamentos e exemplos complementares


## O problema que vamos resolver

Imagine duas pessoas tentando reservar o último ingresso de um evento. O sistema consulta o estoque, verifica que existe uma unidade e confirma a reserva. Se duas requisições consultam o estoque antes de qualquer uma atualizá-lo, ambas podem confirmar a mesma vaga.

Esse problema não depende de uma linguagem específica. Ele surge quando diferentes fluxos de execução interagem com estado compartilhado e o resultado depende da ordem em que suas operações ocorrem.

Ao concluir este capítulo, você deverá distinguir concorrência de paralelismo, reconhecer uma race condition, usar um mutex e entender por que um lock local não resolve concorrência entre servidores.

## 1. Concorrência versus paralelismo

Concorrência é organizar tarefas cujos períodos de execução se sobrepõem. Paralelismo é executar efetivamente operações ao mesmo tempo, por exemplo em núcleos diferentes. Uma aplicação pode ser concorrente em um único núcleo: o sistema operacional alterna entre tarefas enquanto uma aguarda I/O.

Uma thread compartilha a memória do processo com outras threads. Processos normalmente possuem espaços de memória separados. Corrotinas, por sua vez, são tarefas que podem ceder a execução em pontos de suspensão. Nenhuma dessas abstrações elimina a necessidade de proteger estado compartilhado.

![Comparação entre atualização perdida e região crítica protegida por lock.](/radar-tech-diario/images/fundamentos-01-concorrencia-flow.svg)

*Diagrama original de estudo. Referência conceitual: [documentação ou publicação técnica](https://docs.python.org/3/library/threading.html). Não é uma figura oficial.*

### A corrida pelo último ingresso

Uma operação de leitura e escrita pode ser dividida em três etapas: ler estoque, tomar uma decisão e gravar o novo valor. Se A e B leem 1, ambas decidem vender. Cada uma grava 0; o estoque final parece correto, mas duas vendas foram confirmadas. Isso é uma atualização perdida combinada com violação de um invariante de negócio.

## 2. Ambiente e instalação

- Python 3.11 ou superior: [instalador oficial](https://www.python.org/downloads/).
- Módulos padrão: [threading](https://docs.python.org/3/library/threading.html) e [concurrent.futures](https://docs.python.org/3/library/concurrent.futures.html). Não precisa de pip.
- Windows: use py -3 no lugar de python3 se necessário. Linux/macOS: python3.

Crie uma pasta concorrencia e salve o arquivo lab.py nela.

```bash
mkdir concorrencia
cd concorrencia
python3 --version
# Salve o código a seguir em lab.py
python3 lab.py
```

## 3. Laboratório: reproduzir e corrigir a corrida

```python
from threading import Barrier, Lock
from concurrent.futures import ThreadPoolExecutor

def run_broken():
    stock = 1
    barrier = Barrier(2)

    def sell():
        nonlocal stock
        seen = stock
        barrier.wait(timeout=5)
        if seen > 0:
            stock = seen - 1
            return True
        return False

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: sell(), range(2)))
    return stock, sum(results)

def run_fixed():
    stock = 1
    lock = Lock()

    def sell():
        nonlocal stock
        with lock:
            if stock <= 0:
                return False
            stock -= 1
            return True

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: sell(), range(2)))
    return stock, sum(results)

broken = run_broken()
fixed = run_fixed()
print("sem lock:", broken)
print("com lock:", fixed)
assert broken == (0, 2)
assert fixed == (0, 1)
```

Saída esperada:

```text
sem lock: (0, 2)
com lock: (0, 1)
```

A barreira força as duas threads a lerem o estoque antes de qualquer atualização. Assim não dependemos de sorte para reproduzir a falha. Na segunda versão, o mutex protege toda a região crítica: verificar e decrementar. Se protegêssemos apenas a escrita, a decisão ainda poderia ser tomada com dados antigos.

Atomicidade significa que, em relação às operações concorrentes que respeitam o mesmo protocolo, a transição protegida é observada como uma unidade. Um lock não torna uma sequência de ações recuperável após falha de processo.

## 4. Locks, CAS e bancos de dados

Em um único processo, um mutex é simples. Em dois pods Kubernetes, cada um tem sua própria memória e seu próprio lock. Ambos podem vender o mesmo ingresso. Nesse cenário, proteja o recurso no banco compartilhado.

```sql
UPDATE tickets
SET stock = stock - 1
WHERE event_id = 42 AND stock > 0;
```

Se exatamente uma linha foi alterada, a reserva ganhou a disputa; caso contrário, não havia estoque ou o evento não existia. Se a criação da reserva exige outra tabela, execute ambas as operações na mesma transação. Não faça uma leitura desprotegida seguida de uma escrita baseada em valor antigo.

Outra técnica é controle otimista por versão (compare-and-set): atualize somente se a versão atual corresponde àquela que foi lida. Se outra transação já alterou a versão, releia e decida se deve tentar novamente. Funciona bem quando colisões são raras; sob alta contenção pode aumentar retries.

### GIL, deadlocks e contenção

O GIL de builds tradicionais do CPython não é um contrato que protege invariantes da aplicação. Há trocas de contexto e operações que liberam o GIL; builds sem GIL também existem. Use primitivas explícitas. Um deadlock acontece quando tarefas aguardam recursos em ciclo. Para reduzi-lo, adquira locks em ordem consistente e evite manter um lock durante chamadas remotas. Monitore tempo de espera, filas e latência, não só CPU.

## 5. Exercícios

1. Troque o estoque para 10 e crie 100 tentativas na versão protegida. Verifique que exatamente 10 são aceitas.
2. Modele dois locks adquiridos em ordens diferentes. Desenhe o ciclo de espera sem criar um teste que fique preso indefinidamente.
3. Converta a reserva em uma atualização condicional no SQLite ou PostgreSQL e trate zero linhas alteradas.
4. Compare mutex, semáforo e fila: qual protege um único recurso, qual limita a concorrência e qual permite desacoplar produtor e consumidor?

Pista: o invariante é estoque inicial = estoque restante + vendas confirmadas. Escreva esse invariante como teste, inclusive em situações de falha.

## Nota de validação

Corrida pelo último ingresso e correção com lock reproduzidas em um teste local equivalente. Os exemplos representam laboratórios locais, não validação de sistemas de produção.

## Referências

- [Python — threading](https://docs.python.org/3/library/threading.html)
- [Python — concurrent.futures](https://docs.python.org/3/library/concurrent.futures.html)
- [PostgreSQL — isolamento de transações](https://www.postgresql.org/docs/current/transaction-iso.html)

Próxima aula: [ACID e transações](/radar-tech-diario/artigos/fundamentos-02-acid/).
