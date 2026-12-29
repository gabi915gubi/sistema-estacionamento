# ParkControl — Sistema de Gestão de Estacionamento

Aplicação desktop em Python, Tkinter e SQLite para controlar entradas, saídas, vagas, movimentações e relatórios de um estacionamento.

## Etapa 3 — Dashboard operacional

A interface foi reorganizada para se aproximar da referência visual definida para o ParkControl, mantendo o banco de dados e as regras de negócio existentes.

- Menu lateral com Dashboard, Veículos, Entrada, Saída, Relatórios e Configurações.
- Cabeçalho com identidade ParkControl, imagem de garagem industrial e data/horário locais.
- Indicadores calculados a partir dos registros reais: veículos no pátio, entradas do dia, saídas do dia e arrecadação do dia.
- Mapa esquemático interativo, com vagas identificadas por código e setor.
- Seleção de vaga ocupada para consultar placa, posição, entrada e registro.
- Atalhos do mapa para preparar uma entrada em vaga livre ou uma saída de veículo estacionado.
- Movimentações recentes derivadas dos registros reais. O painel não cria movimentações demonstrativas.
- Tela Veículos com histórico, busca, localização no mapa, atualização de placa e exclusão de registros encerrados.
- Tela Configurações para cadastrar vagas e vincular registros antigos ainda sem posição.
- Tela Relatórios para gerar o PDF do histórico.
- Ícones oficiais Font Awesome Free 6.7.2, empacotados localmente para funcionar sem internet; a cor é aplicada pela interface e não há emojis usados como ícones.
- O símbolo de veículo no mapa usa o pictograma externo `car-top-view` (vista superior), com tamanho ampliado e suavização por renderização em escala 4x. Cada placa recebe uma cor de carroceria pseudoaleatória e estável: o mesmo veículo conserva sua cor ao redesenhar o mapa e ao reiniciar a aplicação.
- Os SVGs originais, arquivos de licença e aviso de atribuição estão em `assets/icons/`.

Quando o banco estiver vazio, os indicadores aparecem zerados e a lista de movimentações mostra que ainda não há registros. Nenhum veículo fictício é inserido no banco.

## Mapa e configuração física

A planta organiza as vagas pelos campos `setor`, `linha` e `coluna` cadastrados no SQLite. Ela é esquemática: não representa automaticamente as dimensões arquitetônicas do local. Antes de usar a posição como referência física, cadastre os setores e as posições de acordo com o desenho real do estacionamento.

A seleção de uma vaga ocupada exibe as informações do veículo. A seleção de uma vaga livre permite abrir a tela de Entrada com a vaga previamente escolhida. A saída libera a posição conforme as regras de negócio existentes.

## Estrutura do projeto

```text
sistema-estacionamento/
├── estacionamento.py
├── database.py
├── services.py
├── reports.py
├── estacionamento.db       # banco local, não deve ser substituído por um ZIP de atualização
├── requirements.txt
├── assets/
│   ├── garage_header.png
│   └── icons/
│       ├── svg/             # fontes vetoriais originais Font Awesome Free
│       ├── png/             # versões locais para Tkinter
│       └── THIRD_PARTY_NOTICES.txt
└── tests/
    └── test_services.py
```

## Ícones e atribuição

O ParkControl utiliza pictogramas do Font Awesome Free 6.7.2, de Fonticons, Inc. Os arquivos SVG originais mantêm os comentários de atribuição e os avisos de licença. A arte dos ícones é distribuída sob Creative Commons Attribution 4.0 International (CC BY 4.0). Consulte `assets/icons/THIRD_PARTY_NOTICES.txt` e `assets/icons/FONT_AWESOME_LICENSE.txt`.

## Instalação e execução no Windows

Abra o PowerShell na pasta que contém `estacionamento.py` e execute:

```powershell
python -m pip install -r .\requirements.txt
python .\estacionamento.py
```

## Testes

Os testes usam bancos temporários e não alteram `estacionamento.db`:

```powershell
python -m unittest discover -s .\tests -p "test_*.py" -v
```

## Banco de dados e segurança dos dados

O banco `estacionamento.db` fica na mesma pasta de `estacionamento.py`. Ele não é distribuído nos pacotes de atualização. Antes de substituir arquivos da aplicação, feche a janela do ParkControl e faça uma cópia de segurança do banco.

A interface desta etapa não exige migração adicional do esquema. `database.py`, `services.py` e `reports.py` continuam responsáveis pela persistência, regras de entrada/saída e PDF.

## Regras de negócio mantidas

- Placas são normalizadas e validadas nos formatos brasileiro antigo e Mercosul.
- Uma placa não pode ter duas entradas ativas.
- Uma vaga não pode ser ocupada por dois veículos simultaneamente.
- A entrada exige uma vaga livre e válida.
- A saída grava data e horário, calcula a cobrança e libera a vaga.
- A cobrança mantém R$ 5,00 por hora, mínimo de uma hora e arredondamento para cima.
- Registros ativos não podem ser excluídos; a saída deve ser registrada primeiro.
- Registros antigos ativos sem vaga podem ser vinculados em Configurações.


## Ajuste visual dos indicadores (Etapa 7)

Os ícones dos cartões superiores (veículos no pátio, entradas, saídas e arrecadação)
foram atualizados a partir dos SVGs originais do Font Awesome Free, rasterizados em
1024 × 1024 px e exibidos em 44 × 44 px. Isso melhora a definição em escalas de tela
maiores do Windows. Não altera banco de dados, regras de negócio nem a ilustração
dos veículos dentro do mapa.
