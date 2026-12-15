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
