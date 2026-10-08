# Guia de uso

Como instalar, rodar, fazer backup e alimentar o sistema. Para entender os cálculos, veja [CONCEITOS.md](CONCEITOS.md); para importar muitos lançamentos de uma vez, [IMPORTACAO_DADOS.md](IMPORTACAO_DADOS.md). No arquivo de importação, a coluna opcional `metodo_pagamento` (pix, debito, boleto, transferencia, dinheiro, outro) diz como foi pago; em branco, o sistema usa o cartão, as palavras da descrição (“PIX TRANSF”, “PAGTO ELETRON COBRANCA”, “COMPRA DEBITO”) e, por fim, pix. Linhas seguidas com o mesmo `id_agrupamento` formam um PIX (ou qualquer despesa) dividido em itens.

## Instalação e primeiro uso

Pré-requisitos: Python 3.12+ e [uv](https://docs.astral.sh/uv/).

```bash
git clone <url-do-repositorio> financas-pessoais && cd financas-pessoais
uv sync
cp .env.example .env          # ajuste as variáveis, se quiser
uv run financas init          # cria data/, aplica migrations e semeia categorias
uv run financas institution add "Banco do Brasil" --color "#F2B705"
uv run financas account add "Conta corrente" -i "Banco do Brasil"
uv run financas serve         # http://127.0.0.1:8000
```

### Windows (nativo, sem WSL)

Funciona direto no PowerShell ou no `cmd.exe`, sem WSL:

```powershell
winget install --id astral-sh.uv     # uma vez só (instala o uv)
uv sync                              # dependências (cria .venv)
.\run_windows.bat                    # sincroniza e inicia o painel em http://127.0.0.1:8000
```

- `run_windows.bat` usa um ambiente próprio, `.venv-win`, para não brigar com o `.venv` Linux do WSL (se você usa os dois no mesmo repositório). Ele roda `uv run financas serve --host 127.0.0.1 --port 8000`; pare com `Ctrl+C`.
- Os outros comandos funcionam igual: `uv run financas backup`, `uv run pytest -q`. Se usar o `.venv-win`, defina antes `$env:UV_PROJECT_ENVIRONMENT = ".venv-win"` (PowerShell) ou `set UV_PROJECT_ENVIRONMENT=.venv-win` (cmd).
- O painel só escuta neste computador (`--host` aceita apenas `127.0.0.1`, `localhost` ou `::1`).
- **Não deixe a pasta `data/` dentro de uma pasta sincronizada na nuvem** (OneDrive, Google Drive): o arquivo do banco corrompe. No disco local do Windows (NTFS) o SQLite usa o modo WAL normalmente.
- Use o `git` do Windows **ou** o do WSL no mesmo repositório, não os dois misturados (o `.gitattributes` mantém LF nos arquivos, exceto `.bat`).

### Windows + WSL

Se você prefere o WSL, rode tudo **dentro do WSL** (Ubuntu):

- O repositório fica no disco do Windows (`/mnt/c/Users/<seu-usuario>/Code/financas-pessoais`). Isso funciona, mas o SQLite nesse disco é mais lento e menos confiável: não rode dois processos escrevendo no banco ao mesmo tempo e **não deixe a pasta `data/` dentro de uma pasta sincronizada na nuvem** (OneDrive, Google Drive), que corrompe o arquivo.
- Use o `git`, o `uv` e o `python` do WSL, não os do Windows. O `.venv` é um ambiente Linux.
- Abra o painel no navegador do Windows em `http://localhost:8000`.

### Configuração

| Variável | Padrão | Para quê |
|---|---|---|
| `FINANCAS_DB_URL` | `sqlite:///data/financas.db` | Banco de dados |
| `FINANCAS_DATA_DIR` | `data/` | Dados e backups |
| `FINANCAS_HOST` | `127.0.0.1` | Endereço do servidor web |
| `FINANCAS_BACKUP_WARN_DAYS` | `7` | Aviso de backup antigo |
| `FINANCAS_VALUATION_STALE_DAYS` | `35` | Aviso de avaliação de investimento desatualizada |
| `FINANCAS_FGC_LIMIT_CENTS` | `25000000` | Limite do FGC por instituição (R$ 250.000) usado na exposição. Confirme o valor vigente no site do FGC |

## Comandos

| Comando | O que faz |
|---|---|
| `financas init` | Prepara o ambiente local |
| `financas institution add \| list` | Instituições, com `--color` e `--image` opcionais |
| `financas account add \| list \| deactivate` | Contas correntes e de investimento (cartões: `card add`), com saldo de hoje |
| `financas category add \| list` | Categorias (as iniciais são criadas pelo `init`) |
| `financas add 45,90 "Padaria"` | Receita, despesa ou estorno (`-k income`, `-c food`, `-d 10/07/2026`, `-r`) |
| `financas transfer 500,00 --from "Conta corrente" --to Caixinha` | Transferência entre contas (aporte, resgate, ...) |
| `financas list \| delete` | Lançamentos do mês; apagar um lançamento |
| `financas balance set \| list` | Saldo informado; mostra a diferença para o saldo calculado |
| `financas balance calibrate -t "Conta=44,86" --opening 01/01/2026 --on 08/10/2026 [--apply]` | Calcula o saldo de abertura que faz a conta chegar ao saldo conhecido numa data (simulação por padrão; com `--apply` faz backup e remove os saldos intermediários que ficam redundantes) |
| `financas summary -m 2026-07 \| -y 2026` | Totais do mês ou do ano |
| `financas style institution \| account \| category` | Cor e imagem escolhidas por você |
| `financas log show` | Últimas falhas registradas neste computador (também em Mais → Diagnóstico) |
| `financas card add \| edit \| list` | Cartões: vencimento, dias de fechamento antes do vencimento (`--closes-before-due`), limite, comprometido e disponível |
| `financas card buy` | Compra no cartão: à vista, parcelada ou em andamento; mostra o cronograma e a explicação da fatura antes de salvar |
| `financas card installments` | Parcelas ativas: pagas, restantes e quanto falta pagar |
| `financas statement list \| show \| pay \| inform \| difference \| dates` | Faturas: situação, pagamento (parcial ou total), conferência com o total do banco, diferença e correção de datas |
| `financas invest list` | Contas de investimento: valor atual (líquido), aportes, rendimento, retorno e idade da avaliação |
| `financas invest value CONTA 10.000,00 --gross 10.200,00` | Registra a avaliação de uma conta (líquido e, opcional, bruto) e mostra o rendimento desde a anterior |
| `financas invest flow CONTA 500,00 --from "Conta corrente"` | Aporte (ou `--withdraw` para resgate): é transferência, não receita nem despesa No resgate, o formulário web aceita o **valor líquido recebido**: a diferença para o bruto (imposto, taxas) sai como transferência sem contrapartida, nunca como despesa |
| `financas invest settings CONTA --class fixed_income --emergency --tracking holdings` | Classe, reserva de emergência e nível de controle (por conta ou por aplicação) |
| `financas invest holding add \| list \| value \| flow \| redeem \| flags` | Aplicações de renda fixa (CDB, LCI, Tesouro...) numa conta controlada por aplicação |
| `financas invest ladder \| liquidity \| fgc \| emergency` | Escada de vencimentos, faixas de liquidez, exposição ao FGC por grupo e cobertura da reserva de emergência |
| `financas invest year 2026` | Aportes, rendimento capitalizado (não é renda), distribuições e posição em 31/12 |
| `financas budget show [-y 2026] \| set CATEGORIA 700,00 [--clear]` | Matriz de orçamento: categoria × mês, média, meta e média − meta |
| `financas recurring list \| alerts` | Matriz das despesas recorrentes e alertas (sumiu, mudou de valor, apareceu) |
| `financas account flow CONTA -m 2026-07` | Fluxo diário: entradas, saídas, resultado e saldo corrido |
| `financas networth` | Patrimônio líquido: caixa + investimentos − faturas; parcelas futuras à parte |
| `financas backup` | Cópia consistente do banco e das imagens em `data/backups/` |
| `financas serve` | Painel web local (seus dados reais, `data/financas.db`) |
| `financas demo` | Painel web com dados **fictícios** (`data/demo.db`, porta 8001), isolado dos dados reais |
| `financas seed-demo --force` | Apaga e recria `data/demo.db` do zero |
| `financas COMANDO --demo` | Qualquer comando de leitura contra o banco de demonstração (`summary --demo`, `networth --demo`...) |

Exemplos de compra no cartão:

```bash
# R$ 301,00 em 3x, comprados em 26/07; a fatura é calculada e explicada
financas card buy --card "Cartão X" --date 2026-07-26 --total 301,00 --installments 3

# compra já em andamento: parcela 3 de 10, de R$ 61,88, na fatura de set/2026
financas card buy --card "Cartão X" --installment-value 61,88 --current 3 --of 10 --statement 2026-09
```

### Lançamentos: ano, mês e filtros

Os botões **Ano** e **Por mês** de Lançamentos sempre começam limpos (sem filtros herdados); as setas de mês ou ano mantêm os filtros ativos. Ao salvar um lançamento que ficaria escondido pelos filtros atuais, eles são removidos para a linha aparecer e ser destacada.

## Corrigir lançamentos, renomear categorias e antecipar parcelas (pelo site)

- **Valores digitados como no caixa eletrônico:** em qualquer campo de valor, os dígitos entram pela direita (`1` vira `0,01`, `1000` vira `10,00`, `100000` vira `1.000,00`). Apagar remove o último dígito.
- **Editar um lançamento** (Lançamentos → *Editar*): valor, data, descrição, categoria, conta e observações. **Transferências entre suas contas também são editáveis:** o formulário mostra conta de origem, conta de destino, valor, data e descrição, e as **duas pontas** mudam juntas (valor e data nas duas; origem na saída; destino na entrada); pagamentos de fatura têm o próprio formulário. Parcelas só permitem ajustar o valor; lançamentos de uma fatura **paga** são histórico e não mudam. Se a fatura já **fechou** (e não foi paga), o sistema avisa e pede a confirmação “Estou ciente de que a fatura já está fechada”. Mudar a data ou o cartão de uma compra recalcula a fatura pela regra de fechamento do cartão.
- **Excluir categoria e mudar o grupo** (Categorias): “Excluir” abre uma confirmação na própria linha. Sem lançamentos, é uma confirmação simples. Com lançamentos (contam também os itens de despesas divididas e os parcelamentos), você escolhe **mover tudo para outra categoria** ou **deixar como “Não categorizado”** (despesas vão para “Não categorizado” e receitas para “Outras receitas”: nenhum lançamento fica sem categoria, e ele aparece com a etiqueta “Não categorizado”). Valores, datas e contas nunca mudam, a meta de orçamento da categoria some com ela, e tudo acontece de uma vez (ou nada). As categorias que o sistema usa (Transferência, Estorno, Não categorizado, Outras receitas e Rendimentos) não podem ser excluídas. A coluna **Grupo** é um seletor: trocar salva na hora, só com os grupos que combinam com o tipo (despesa: Essencial, Não essencial, Encargos ou Revisar; receita: Renda).
- **Renomear categoria** (Categorias → lápis): o nome é único, sem diferenciar maiúsculas e acentos. A chave interna da categoria não muda.
- **Antecipar parcelas** (Cartões → *Antecipar parcelas*): escolha as parcelas que ainda não foram cobradas e elas passam para a **fatura aberta**. A numeração (`4/10`) e o total da compra não mudam. O desconto é opcional: uma taxa ao mês (calculada pelos dias adiantados) ou o valor que o banco informou; ele entra como um estorno na mesma fatura. Parcelas de faturas já abertas, fechadas ou pagas não podem ser antecipadas.

- **Parcelas:** a pencil abre o formulário completo da parcela (descrição, categoria, valor, observações e estabelecimento). Marque “Aplicar nova descrição e categoria a todas as parcelas” para espalhar a mudança pelas parcelas de faturas ainda abertas ou futuras. “Apagar” remove as parcelas pendentes e mantém as de faturas já pagas.
- **Compra estornada:** marque a caixa no formulário do lançamento. Ele continua na lista (riscado, com a etiqueta “Estornada”), mas sai da fatura, do limite, dos totais e dos gráficos. Em parcelas, dá para marcar todas as pendentes de uma vez.
- **Dividir em itens:** em “Adicionar itens / Dividir categorias”, divida uma despesa (por exemplo, R$ 380,00 de mercado) em itens com categorias diferentes. Os itens precisam somar o valor do lançamento (“Restam R$ …”). A fatura e o saldo continuam vendo o lançamento inteiro; os gastos por categoria seguem os itens.
- **Modo de Seleção** (Lançamentos e Cartões → *Selecionar*): aparece uma caixa em cada linha e, embaixo, uma barra com **Cancelar**, **Apagar (N)** e **Mesclar lançamentos**. Só dá para marcar lançamentos do **mês atual**; os de meses anteriores (e os de faturas pagas) ficam com a caixa tracejada e, ao tocar, a tela explica o motivo. Esc ou *Cancelar* saem do modo.
  - **Apagar (N):** abre uma confirmação (“Apagar 5 lançamentos?”) e só apaga depois do seu OK, tudo ou nada. Compras parceladas na seleção removem as parcelas pendentes e mantêm as de faturas já pagas (a confirmação mostra quantas). Os saldos, as faturas e o limite se recalculam na hora. Até 200 lançamentos por vez; para meses anteriores use o “Apagar” da própria linha.
  - **Mesclar lançamentos:** marque duas ou mais despesas **do mês atual**, da mesma conta (ou da mesma fatura do cartão): elas viram um lançamento com a soma, cada original como um item. Compra parcelada, estornada ou que já tem itens não pode ser mesclada (mas pode ser apagada).
- **Estabelecimento:** campo opcional com sugestões do que você já digitou. Em Análises, “Principais Estabelecimentos & Vendedores” mostra total, frequência, ticket médio e categoria principal de cada um.

- **Forma de pagamento (PIX, Débito, Boleto):** em uma conta corrente, o formulário de lançamento mostra **PIX | Débito | Boleto | Outro** para uma despesa e **PIX | TED | Outro** para uma receita (as opções trocam sozinhas ao alternar Despesa e Receita; PIX já vem marcado e, se a opção marcada não existir do outro lado, volta para PIX). Transferência (DOC) e dinheiro aparecem quando vêm de um arquivo importado. A forma aparece como uma etiqueta ao lado da descrição. Compras no cartão são sempre “Cartão de crédito” e não pedem a forma. Lançamentos antigos ficam sem forma (“não informado”) até você editar. A forma não muda saldo, fatura nem total: serve para filtrar.
- **Descrição opcional:** pode deixar a descrição em branco: o lançamento ganha o nome da categoria (receita em “Salário” vira “Salário”, despesa em “Supermercado” vira “Supermercado”). Sem categoria escolhida (ou em “Não categorizado”, ou dividido em itens) o título é “Sem descrição”.
- **Sugestões ao digitar a descrição (Lançamentos):** o campo oferece o que você costuma lançar (últimos 180 dias, sem internet nem modelo: conta quantas vezes e quão recentemente, tudo na própria página). Ao escolher uma sugestão, o formulário já marca a **categoria**, a **conta ou cartão**, a **forma de pagamento** e, se o valor ainda estiver vazio e for sempre o mesmo (ou quase sempre), o **valor habitual**. Despesas e receitas têm listas separadas; uma receita nunca sugere Débito nem Boleto. A mesma lista, para consulta, está em `/entries/suggestions?flow=expense&q=almoco`.
- **Sugestões também para transferências e estabelecimentos:** com “Transf.” marcado, a descrição sugere as suas transferências anteriores (até 2 anos; cada transferência conta uma vez) e, ao escolher, já marca a conta de origem, a de destino, a nota de investimento e o valor habitual. O campo **Estabelecimento** (em todos os formulários) sugere **todos** os estabelecimentos que você já digitou, de qualquer conta, sem diferenciar maiúsculas e acentos (“pao” acha “Pão de Açúcar”); os antigos continuam na lista, só aparecem depois dos frequentes e recentes. Setas e Enter escolhem sem enviar o formulário.
- **Ano inteiro e filtros de várias contas e categorias (Lançamentos):** o botão **Ano 2026** (ao lado das setas do mês) mostra todos os lançamentos do ano, com um divisor por mês (“📅 Outubro 2026 · N lançamentos · Gastos: R$ …”) e, sob cada mês, os dias com “Gastos do dia” e “Saldo da conta”; as setas passam a navegar de ano em ano, “Por mês” volta ao mês, e o resumo vira **Receitas do ano, Gastos do ano e Resultado anual** (categorias neutras ficam fora). **Contas** e **Categorias** agora são listas com caixas de seleção: marque várias (“Contas (2)”, “Categorias (4)”), com “Selecionar todas”, “Limpar” e a opção “Não categorizado”; o filtro **soma** as escolhas dentro de cada lista e **cruza** as listas entre si (conta E categoria). A lista atualiza quando você fecha o menu (clicando fora, Esc ou “Aplicar”). Com várias contas, “Saldo da conta” soma os saldos delas no fim do dia. O endereço aceita `?account=a&account=b` e `?category=x&category=y` (também `account_id` e `category_id`).
- **Conta sempre escolhida por você:** o formulário de lançamento rápido abre com “Selecione a conta…” e não deixa salvar sem uma conta (no navegador e no servidor), para nenhum lançamento cair na conta errada por descuido. O que você já digitou fica na tela se faltar a conta.
- **Painel de lançamento rápido com rolagem própria:** no computador o painel fica fixo na tela, com rolagem independente do restante (a roda do mouse dentro dele não rola a lista) e o botão “Salvar lançamento” sempre à vista.
- **Renomear instituições e contas:** em *Contas*, “Renomear” (instituição) e “Renomear <conta>” (conta corrente, investimento ou cartão); em *Investimentos*, “Renomear conta” fica ao lado dos ajustes de cada conta. O nome vale na hora em todas as telas (lançamentos, etiquetas de transferência, seletores e filtros), pois o sistema liga tudo pelo identificador. O nome não pode ficar vazio nem repetir o de outra conta (ou instituição); descrições já gravadas, como “Transferência: A → B”, são histórico e mantêm o texto original.
- **Filtros por forma de pagamento (Lançamentos):** acima da lista há os atalhos **Todos · Cartão de Crédito · PIX · Débito · Boleto**. “Cartão de Crédito” junta os lançamentos de **todos** os cartões; os outros juntam todas as contas correntes. O filtro troca só a lista (sem recarregar a página) e mantém o mês, a busca e os demais filtros; o endereço da página guarda a escolha. Trocar de mês e salvar um novo lançamento também mantêm o mês e os filtros ativos. Enquanto houver algum filtro (forma de pagamento, tipo, conta, categoria ou busca), aparece **Limpar filtros**, que volta a “Todos” e limpa a busca sem sair do mês.
- **Dividir um PIX, débito ou boleto em itens:** o mesmo “Adicionar itens / Dividir categorias” do cartão vale para despesas da conta corrente (por exemplo, um PIX de R$ 180,00 na feira: Hortifruti R$ 110,00 + Açougue R$ 70,00). A conta é debitada **uma vez**, pelo total; os itens só definem as categorias. Os itens precisam somar o valor (“Restam R$ …”). Para um TED/DOC a terceiros, lance uma **despesa** com a forma “Transferência”; transferências entre suas próprias contas continuam fora dos gastos.
- **Compras Mais Caras (Análises):** as 5 (ou 10) maiores despesas do mês, da maior para a menor. Compra parcelada aparece uma vez, pelo total, na data da compra; despesa dividida em itens, uma vez, pelo valor inteiro; estornos, transferências, pagamentos de fatura e receitas ficam de fora.
- **Todos os cartões (Cartões):** o botão “Todos os cartões” mostra a **fatura consolidada** (soma das faturas atuais), o limite comprometido dos cartões que têm limite e uma linha do tempo única; os atalhos com o nome de cada cartão escolhem quais entram na soma (pelo menos um fica sempre ligado). “Ver lançamentos anteriores” traz as faturas passadas, 50 por vez.
- **Renomear um cartão ou mudar a cor (Cartões):** no painel do cartão (Cartões, com o cartão escolhido) o lápis ao lado do nome abre “Nome do cartão” e “Cor”. O novo nome aparece nas faces, nos atalhos, na coluna Cartão e nos lançamentos; não pode repetir o de outra conta ou cartão (maiúsculas e acentos não contam). Fatura, limite e totais não mudam: o sistema liga tudo ao cartão pelo identificador, nunca pelo nome (um “Banco Inter cartão” com til se comporta como qualquer outro). O limite comprometido soma o que falta pagar de cada fatura; um crédito em uma fatura (pagamento a mais, estorno maior que as compras) não abate o que outra fatura deve.

- **Transferências, aportes e resgates:** cada transferência são duas pontas ligadas. Na lista, a saída mostra “↔ Para: conta” (ou “↔ Aporte: corretora / nota” quando o destino é um investimento) e a entrada mostra “↔ De: conta”; clicar na etiqueta leva à outra ponta. Ao escolher uma **conta de investimento** no formulário de transferência aparece **Destino do aporte** (ou **Origem do resgate**): “Saldo livre da conta / corretora” ou uma de suas notas (CDB, Tesouro…); em contas controladas por aplicação a nota é obrigatória. Apagar uma ponta pede confirmação e apaga as duas. Transferências nunca contam como receita ou despesa.
- **Ligar transferências antigas (`financas reconcile-transfers`):** procura lançamentos que são as duas pontas da mesma transferência (valores iguais de sinais opostos, em contas diferentes, com no máximo 1 dia de diferença; palavras como PIX/TED reforçam a confiança). `--dry-run` (padrão) só mostra a tabela com a confiança; `--apply` faz um backup e liga os pares seguros (≥ 70%): os dois lançamentos viram uma transferência e **deixam de contar como receita e despesa**. Pares ambíguos nunca são ligados. Não rode `--apply` no seu banco real antes de importar os extratos de todos os bancos.
- **Atualizar o saldo de um investimento:** em Investimentos, “Atualizar saldo” (por conta) e “Atualizar saldo da nota” (por aplicação) pedem a **data de referência** e o **saldo bruto**; registrar de novo na mesma data corrige o valor. Cada nota tem um **histórico** (data, saldo bruto, rendimento no período, lucro total e rentabilidade acumulada), com editar e apagar por linha. **Lucro = saldo − custo** (aportes líquidos; numa nota, o valor aplicado mais os aportes depois dele); **rentabilidade = lucro ÷ custo**; **rendimento no período = variação do saldo − aportes e resgates do período**. Os cartões “Saldo atual · Total aportado · Lucro total” somam tudo o que tem saldo registrado. O sistema não calcula imposto.
- **Gastos do dia e Saldo da conta (Lançamentos):** o cabeçalho de cada dia mostra **Gastos do dia** (despesas menos estornos, sem transferências nem categorias neutras; “R$ 0,00” num dia sem gasto) e **Saldo da conta**: o saldo **acumulado no fim daquele dia** (saldo informado ± todas as movimentações até ali, inclusive as duas pontas das transferências), igual ao extrato do banco. Sem filtro é a soma das contas correntes; filtrando por uma conta, o saldo dela. Verde com saldo positivo, vermelho se a conta ficou negativa, neutro em zero; sem saldo informado aparece “indisponível” (nunca zero).
- **Reembolsos e gastos de terceiros (categoria neutra):** quando o dinheiro só **passa** pela sua conta (você paga a conta de luz do pai e ele devolve por PIX), use a categoria **Reembolso / Terceiros** (já vem pronta) ou marque “Categoria neutra” em *Categorias* (cadastro ou coluna “Neutra”). O saldo do banco continua exato, centavo a centavo, mas esses lançamentos **ficam fora** dos gastos, das receitas, do orçamento, dos recorrentes, dos gráficos e do “Gastos do dia”. Eles aparecem com a etiqueta “Neutro” e o valor esmaecido, e o resumo mostra “Em trânsito / Reembolsos: pagos … · recebidos …”. Uma categoria neutra aceita despesa e receita.
- **Investimentos: caixa livre, aplicado e movimentações:** em cada conta controlada por notas, os cartões mostram **Patrimônio total**, **Saldo em caixa (livre)** (dinheiro que chegou por transferência e ainda não está em nenhuma nota, com o atalho “+ Alocar em nota / CDB”), **Saldo aplicado** (valor de mercado das notas ativas) e **Rentabilidade** (lucro sobre o aporte líquido). Saldo livre = aporte líquido (transferências recebidas − enviadas) − custo das notas; lucro = patrimônio − aporte líquido (o ganho de uma nota resgatada continua no lucro). Duas abas por conta: **Aplicações & Notas** e **Movimentações de Capital** (aportes e resgates, com data, origem/destino e valor); a lista de todas as contas está na seção “Movimentações de Capital”. Ao transferir para uma conta de investimento, “Destino do aporte” aceita “Saldo livre” (alocar depois) ou uma nota. Se uma nota não tem aporte registrado, o painel avisa quanto falta lançar.
- **Trocar o tipo de controle da conta de investimento:** “Controle por Notas/Aplicações” (CDBs e fundos individuais) ou “Controle Global” (um saldo só). Transferências nunca impedem a troca. Com aplicações ativas, o sistema explica o que fazer (encerrar ou excluir as aplicações) ou, se você marcar “Arquivar as aplicações e trocar”, guarda-as no histórico (fora dos totais; nada é apagado). Indo para Notas com avaliações da conta inteira, marque “Trocar mesmo assim”: elas ficam guardadas, mas deixam de contar.
- **Notas de investimento, saldos e rentabilidade:** em *Investimentos*, uma conta em “Controle por Notas/Aplicações” guarda cada CDB/título como uma **nota** (*Nova aplicação*). Para registrar a evolução, use **Atualizar saldo da nota** com a **data de referência** e o **saldo bruto**: cada data vira um ponto da linha do tempo (registrar de novo na mesma data corrige). O **Histórico** da nota mostra, por data, saldo bruto, rendimento no período, lucro total e rentabilidade acumulada (verde/vermelho), com editar e apagar por ponto. Aportes são transferências da conta corrente (escolha a nota em “Destino do aporte”, ou deixe em “Saldo livre” para alocar depois).
- **Editar transferências ligadas:** no feed, a saída mostra “↔ Para: conta” (ou “↔ Aporte: …”) e a entrada “↔ De: conta”; o lápis de qualquer ponta abre o formulário com origem, destino, valor, data, descrição e nota, e **as duas pontas mudam juntas**. Apagar uma ponta apaga as duas, depois de confirmar.
- **Cor de contas e cartões:** o seletor tem a bolinha (abre a janela de cores do sistema), o código `#RRGGBB`, cores sugeridas e o **conta-gotas** (nos navegadores que oferecem). “Sem cor própria” volta a usar a cor da instituição. A cor vale ao salvar, sem marcar nada além dela.

- **Pagamento de fatura:** o lápis também aparece nas linhas de pagamento (em Lançamentos e na fatura em Cartões). Dá para mudar o valor, a data, a conta de origem e as observações; as duas pontas do pagamento andam juntas. Se o valor ficar menor que a fatura, ela volta a “Fechada” (a pagar); saldos e limite se recalculam.
- **Data do pagamento da fatura:** o pagamento não pode ter **data futura** (por enquanto não existem agendamentos: um pagamento futuro distorceria os saldos de hoje e o status da fatura) e não pode ser **anterior ao vencimento da fatura anterior** do mesmo cartão (na primeira fatura do cartão, o limite inferior é o dia em que o ciclo abre). Os dois limites valem inclusive: dá para pagar exatamente no vencimento anterior ou hoje. O campo de data já mostra o intervalo (“A data do pagamento deve estar entre 05/09/2026 (vencimento da fatura anterior) e hoje (03/10/2026)”), avisa em vermelho assim que você digita uma data fora dele e bloqueia o botão de salvar; o servidor confere de novo. Ao editar um pagamento antigo, só a data é conferida quando você a altera.
- **Compra parcelada em Lançamentos:** a compra aparece **uma vez só**, no dia em que foi feita, com o total (“−R$ 450,00”), o selo “3 x R$ 150,00” e, se tiver itens, a lista “▾ 2 itens” com o valor de cada item e como ele cai nas parcelas (“Monitor Gamer: R$ 350,00 (2x R$ 116,67 + 1x R$ 116,66)”). As parcelas mês a mês continuam na tela **Cartões** (cada fatura mostra sua parcela e os itens dela). Ao editar a compra em Lançamentos dá para mudar a **data da compra**: as parcelas em faturas abertas ou futuras são remarcadas para as faturas certas; parcelas em faturas fechadas ou pagas ficam como estão (e, se a primeira parcela já está numa fatura fechada ou paga, a data não pode mais mudar).

- **Estabelecimento pelo texto:** ao lançar uma despesa, se você escrever a descrição como “Mouse Gamer - Kabum” e deixar o estabelecimento vazio, o sistema separa os dois: descrição “Mouse Gamer”, estabelecimento “Kabum”. Nomes conhecidos (Mercado Livre, Shopee, Uber, iFood, Amazon…) ganham sempre a mesma grafia.
- **Revisão Rápida (Revisar):** mostra um lançamento por vez para você confirmar o estabelecimento e a categoria, com sugestões. Atalhos: ← pula, → ou Enter salva e avança. Em parcelas, o que você salva vale para todas as parcelas da compra.
- **Preencher lançamentos antigos:** `financas merchants backfill --dry-run` mostra quantos mudariam; sem `--dry-run` aplica (faça `financas backup` antes). Na primeira vez que o banco é atualizado para esta versão, o mesmo preenchimento roda sozinho, depois de um backup automático.

## Modo demonstração

Para mostrar o sistema (portfólio, GitHub, apresentações) sem expor dados reais, o modo demonstração sobe o painel com uma
família **fictícia** de 2026. Ele usa um banco próprio, `data/demo.db`, e nunca abre `data/financas.db`.

### Rodar a demo

```bash
git clone <url-do-repositorio> financas-pessoais && cd financas-pessoais
uv sync
uv run financas demo
```

1. Na primeira execução o comando cria `data/demo.db`, aplica as migrations e gera os dados fictícios (leva alguns
   segundos). Nas seguintes ele só abre o banco que já existe.
2. Abra **http://localhost:8001** no navegador (no Windows com WSL, use o navegador do Windows). Toda tela mostra o aviso
   "Modo demonstração".
3. Para parar, `Ctrl+C` no terminal.

A demo usa a porta **8001**, então pode rodar ao mesmo tempo que o `financas serve` (porta 8000, seus dados reais).
Outra porta: `uv run financas demo --port 8002`.

### Comandos

| Comando | O que faz |
|---|---|
| `uv run financas demo` | Painel web com dados fictícios, em `http://localhost:8001` |
| `uv run financas serve --demo` | Equivale a `financas demo`, mas na porta 8000 (a do `serve`): se o `serve` real estiver rodando, acrescente `--port 8001` |
| `uv run financas seed-demo` | Cria o banco de demonstração se ele ainda não tem dados |
| `uv run financas seed-demo --force` | Apaga `data/demo.db` e gera tudo de novo (use depois de mudar de mês, para as datas acompanharem o dia de hoje) |
| `uv run financas COMANDO --demo` | Qualquer comando contra o banco de demonstração: `summary --demo`, `networth --demo`, `card list --demo`, `statement list --demo`, `invest list --demo`, `backup --demo`... |

Sem `--demo`, os comandos continuam usando seus dados reais. `financas import` não aceita `--demo`.

### O que a demo contém

- **Contas:** Conta BB e Nubank Conta, com saldos informados no fim de cada mês.
- **Cartões:** Ourocard BB (vence dia 5), Nubank Roxinho (vence dia 26) e Inter Black (vence dia 20), cada um com seu
  fechamento. O Nubank passa de 80% do limite (alerta); os outros ficam abaixo.
- **Faturas:** pagas, fechada (a do BB, com diferença para o total do banco), aberta e futuras.
- **Parcelamentos em andamento:** smartphone em 10x, sofá em 6x e passagem aérea em 3x (o resto dos centavos vai para
  a primeira parcela).
- **Investimentos:** Tesouro Selic 2029 e CDB 100% do CDI, com aportes mensais e avaliação a cada fim de mês.
- **Lançamentos:** de janeiro de 2026 até hoje (salário CLT, aluguel, condomínio, supermercado, iFood, Uber, Netflix,
  Spotify, farmácia...), orçamento por categoria e alertas de recorrentes.
- **Gráficos e telas:** patrimônio com mais de 20 pontos, ritmo do mês, fluxo de caixa, categorias, Carta do mês e "E se…".
- **Modo privacidade:** o olho na barra lateral (ou a tecla `P`) desfoca os valores; funciona igual na demo. O desfoque é forte (valores grandes, como o saldo do painel e o centro do gráfico de rosca, ficam ainda mais borrados) e o texto não pode ser selecionado. Por padrão, **passar o cursor não revela nada**; para isso, ative em *Ajustes de Privacidade* a opção “Revelar valores temporariamente ao passar o cursor” (a escolha fica guardada neste navegador).
- **Compra parcelada com itens:** ao lançar uma compra parcelada, use “Adicionar itens” para dividir o total entre categorias (por exemplo, Monitor R$ 350,00 + Cabo R$ 100,00 em 3x). Os itens são distribuídos, centavo a centavo, entre as faturas; a soma dos itens precisa fechar com o total (“Restam R$ …” até fechar). Ao editar uma parcela, “aplicar a todas as parcelas” redistribui os itens nas faturas ainda abertas ou futuras; faturas pagas não mudam.

### Segurança da demonstração

- A demo guarda tudo em `data/demo.db`, `data/demo_images/`, `data/demo_backups/` e `data/demo_logs/`. Nada vai para a
  pasta dos dados reais (`data/financas.db`, `data/images/`, `data/backups/`).
- O programa recusa usar qualquer outro arquivo de banco no modo demonstração, e `seed-demo --force` só apaga arquivos
  da demo.
- A pasta `data/` está no `.gitignore`, com **uma única exceção: `data/demo.db`**, o banco fictício da demonstração, que vai no repositório para a demo funcionar logo após o clone (os arquivos `-wal`/`-shm` dele e todo o resto de `data/` continuam ignorados). Para renovar as datas depois de mudar de mês, use `financas seed-demo --force`.
- Os dados são inventados. Os nomes de bancos aparecem só como texto e cor; nenhum logotipo é incluído.

## Backup e restauração

- **Fazer backup:** `uv run financas backup` grava uma cópia consistente do banco (API de backup do SQLite) e das imagens em `data/backups/<data>/`. O painel avisa quando o último backup é mais antigo que `FINANCAS_BACKUP_WARN_DAYS` (7 por padrão); o botão "Fazer backup agora" da barra lateral faz o mesmo.
- **Guarde cópias fora deste disco.** `data/backups/` divide o destino do disco do projeto: copie a pasta também para outro disco ou dispositivo (você faz essa cópia; o sistema nunca copia dados reais para fora).
- **Restaurar:** com o servidor parado, copie `financas.db` da pasta do backup desejado para `data/financas.db` (e a pasta `images/` para `data/images/`), e suba de novo com `uv run financas serve`. Antes de sobrescrever, guarde o arquivo atual em outro lugar.
- Atualizações do programa que mudam o banco fazem um backup automático antes de migrar. A importação por arquivo também faz backup antes de gravar.

## Privacidade e segurança

- Dados reais ficam em `data/`, fora do git. Bancos de dados, planilhas e `.env` estão no `.gitignore`. Os testes usam apenas dados sintéticos.
- **Como os dados são digitados, o banco local é a única cópia.** Faça backup com `financas backup`. Como o projeto está no disco do Windows, uma cópia em `data/backups/` divide o destino desse disco: mantenha também cópias do backup em **outro disco ou dispositivo**. O painel avisa quando o último backup está antigo.
- O servidor web escuta em `127.0.0.1` por padrão.
- Para o futuro servidor fechado: Docker, acesso só por VPN (Tailscale ou WireGuard) e autenticação antes de qualquer exposição.
