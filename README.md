# Лабораторная работа №4. Эксперимент

* **Студент:** Валиуллин Даниил Равилевич
* **Группа:** P3231
* **Вариант:**
  ```text
  asm | risc | neum | mc | stream | mem | pstr | vector | alg2
  ```

---

## Язык программирования

Диалект языка ассемблера, стилизованный под архитектуру **PowerPC** с векторным расширением **AltiVec (VMX)**. Поддерживаются символьные метки, разделение на секции кода и данных, директива базового адреса `.org`, макросы препроцессора, а также экспорт и импорт символов для раздельной трансляции и компоновки.

### Синтаксис языка (БНФ)

```bnf
<program>            ::= { <line> }
<line>               ::= [ <label_decl> ] [ <statement> ] [ <comment> ] "\n"
<comment>            ::= ( "#" | ";" ) { <any_char> }
<label_decl>         ::= <identifier> ":"

<statement>          ::= <directive> | <instruction> | <macro_directive>

<directive>          ::= ".text"
                       | ".data"
                       | ".section" ( ".text" | ".data" )
                       | ".org" <number>
                       | ( ".global" | ".globl" ) <identifier>
                       | ".extern" <identifier>
                       | ".word" <num_list>
                       | ".byte" <num_list>
                       | ( ".pstr" | ".string" ) <string_literal>

<macro_directive>    ::= ( ".equ" | ".set" | "%define" ) <identifier> [ <any_tokens> ]
                       | ( ".ifdef" | "%ifdef" ) <identifier> "\n" { <line> } ( ".endif" | "%endif" )
                       | ( ".macro" | "%macro" ) <identifier> [ <param_list> ] "\n" { <line> } ( ".endm" | ".endmacro" | "%endmacro" )

<instruction>        ::= <mnemonic> [ <operand_list> ]
<operand_list>       ::= <operand> { "," <operand> }
<operand>            ::= <scalar_reg> | <vector_reg> | <mem_ref> | <immediate> | <identifier>

<scalar_reg>         ::= "r0" | "r1" | ... | "r31" | "sp"
<vector_reg>         ::= "v0" | "v1" | ... | "v31"
<mem_ref>            ::= [ <immediate> | <identifier> ] "(" <scalar_reg> ")"

<immediate>          ::= [ "-" ] ( <decimal_number> | <hex_number> )
<decimal_number>     ::= <digit> { <digit> }
<hex_number>         ::= "0x" <hex_digit> { <hex_digit> }
<string_literal>     ::= '"' { <escape_sequence> | <any_char> } '"'
```

### Семантика и организация данных
* **Модель исполнения:** последовательное потактовое исполнение команд. Поток управления меняется только инструкциями ветвлений (`beq`, `bne`, `blt`, `bge`, `ble`, `bgt`), безусловного перехода (`b`), вызова подпрограмм (`bl`) и возврата (`blr`).
* **Области видимости:** метки по умолчанию локальны для единицы трансляции (файла). Директивы `.globl` / `.global` делают символ доступным линкеру для межмодульных связей. Директива `.extern` объявляет символ, определённый в другом модуле.
* **Секции:**
  * `.text` - исполняемые машинные инструкции.
  * `.data` - статические данные (массивы слов, байты, строки).
* **Формат строк (`pstr`):**
  * Строки Паскаля (Pascal Strings) начинаются с префикса длины размером в 1 байт.
  * Следом располагаются байты символов в кодировке ASCII.
* **Выравнивание:** все 32-битные инструкции и слова `.word` выравниваются по 4-байтовой границе (`address % 4 == 0`).
* **Типизация:** язык нетипизирован на уровне синтаксиса; данные интерпретируются инструкциями как 32-битные целые числа (знаковые в дополнительном коде или беззнаковые), 8-битные байты (ASCII-символы, беззнаковые в `lbz`) или 128-битные векторы ($4 \times 32$ бит).
* **Литералы:** десятичные целые (`42`, `-1`), шестнадцатеричные (`0xFFFF_0004`) и строковые литералы в двойных кавычках (`"Hello\n"`) с поддержкой escape-последовательностей.

---

## Организация памяти

### Модель памяти
* **Архитектура:** Фон-Неймановская байт-адресуемая память единого адресного пространства (адреса `0x00000000`–`0xFFFFFFFF`).
* **Машинное слово:** 32 бита (4 байта).

### Регистры
* **Скалярный регистровый файл (GPR):** 32 регистра по 32 бита (`r0`–`r31`):
  * `r0` - аппаратный ноль при адресации памяти `0(r0)`; запись в него игнорируется.
  * `r1` (`sp`) - указатель вершины стека.
  * `r2`–`r12` - регистры общего назначения / временные (*caller-saved*; в соглашении вызовов `r3` используется для первого аргумента и возврата значения).
  * `r13`–`r31` - сохранённые (*callee-saved*, долгоживущие) регистры общего назначения.
* **Векторный регистровый файл (AltiVec / VMX):** 32 регистра (`v0`–`v31`) по 128 бит:
  * Каждый векторный регистр разбит на **4 дорожки (lanes) по 32 бита** (SIMD $4 \times 32$).
* **Служебные регистры:**
  * `PC` (Program Counter) - 32 бита.
  * `AR` (Address Register) - 32 бита.
  * `IR` (Instruction Register) - 32 бита.
  * `LR` (Link Register) - 32 бита, независимый регистр связи для возврата из подпрограмм. Заполняется командой `bl` (`LR = PC + 4`), восстанавливается в `PC` командой `blr`. Перенос в скалярные регистры и обратно осуществляется инструкциями `mflr` и `mtlr`.
  * `Flags (Z, N)` - флаги состояния АЛУ: $Z$ (Zero), $N$ (Negative). Обновляются при активном сигнале `FLAGS_WE` (инструкции `cmpw`, `cmplw`, `cmpwi`).

### Способы адресации и отображение элементов языка
* **Способы адресации:**
  * *Непосредственная* (`addi`, `cmpwi` - 16-битный литерал в поле `imm16`);
  * *Регистровая* (`add`, `vadduwm` - операнды в `r0–r31` и `v0–v31`);
  * *Регистровая со смещением* (`lwz`, `stw`, `lvx`, `stvx` - эффективный адрес `rA + sext(imm16)`);
  * *PC-относительная со сдвигом `<< 2`* (`beq..bgt`, `b`, `bl` - цель `(PC + 4) + (sext(offset26) << 2)`).
* **Литералы и константы:**
  * Именованные константы (`.equ`, `.set`, `%define`) раскрываются препроцессором до трансляции.
  * Короткие числовые литералы (`[-32768..32767]`) кодируются непосредственно в `imm16`; полные 32-битные константы и адреса (например, MMIO `0xFFFF0004`) собираются парой `lis` + `addi`/`ori` через операторы `@h(...)` / `@l(...)`.
  * Многословные и строковые литералы (`.word`, `.pstr`, массивы) размещаются последовательно в секции `.data` после всех секций `.text`; `.word` предварительно выравниваются по 4 байтам.
* **Переменные:**
  * Скалярные локальные переменные отображаются на регистры `r2–r31` (долгоживущие значения в `r13–r31`), векторные - на `v0–v31`.
  * При нехватке регистров, а также для сохранения регистров и адреса возврата при вызовах функций используется **стек** в верхней памяти (растёт вниз от `r1`/`sp = 0xFFFFFFFF`).
  * Крупные буферы, массивы и строки размещаются в статической памяти секции `.data`.
* **Инструкции, процедуры и прерывания:**
  * Все инструкции имеют длину 4 байта и располагаются последовательно в секциях `.text` начиная с `.org` (по умолчанию `0x00000000`).
  * Процедуры оформляются метками (экспортируются через `.globl`); вызов `bl` сохраняет `PC + 4` в `LR`, возврат `blr` восстанавливает `PC` из `LR`.
  * Аппаратные прерывания отсутствуют (используется синхронный поток `stream`).

### Карта адресного пространства
```text
+-----------------------+ 0x00000000
| Секция кода (.text)   |
+-----------------------+
| Секция данных (.data) |
| - Pascal-строки       |
| - Массивы (.word)     |
+-----------------------+ 0xFFFF0000
| STDIN_DATA (R)        | Порт чтения потока ввода
+-----------------------+ 0xFFFF0004
| STDOUT_DATA (W)       | Порт записи потока вывода
+-----------------------+ 0xFFFF0008
| Стек (вниз)           | <--- r1 (sp)
+-----------------------+ 0xFFFFFFFF
```

---

## Система команд (ISA)

* **Классификация:** архитектура **RISC** типа *load-store* - все арифметико-логические и SIMD-операции выполняются только над регистрами, а обращение к памяти и портам ввода-вывода вынесено в отдельные инструкции (`lwz`, `lbz`, `stw`, `stb`, `lvx`, `stvx`).
* **Ввод-вывод (`mem` + `stream`):** порты `STDIN_DATA` (`0xFFFF0000`) и `STDOUT_DATA` (`0xFFFF0004`) отображены в единое адресное пространство памяти и доступны обычными командами чтения/записи. При чтении из пустого буфера возвращается `-1` (`EOF`), по которому программа завершает чтение и останавливает процессор инструкцией `trap`.

### Форматы команд

```text
1. R-type (Регистровые операции АЛУ):
   [31:26 opcode (6)] [25:21 rd (5)] [20:16 rs1 (5)] [15:11 rs2 (5)] [10:0 pad (11)]

2. I-type (Непосредственные операции / Память):
   [31:26 opcode (6)] [25:21 rd (5)] [20:16 rs1 (5)] [15:0 imm16 (16)]

3. J/B-type (Условные и безусловные переходы, PC-относительные):
   [31:26 opcode (6)] [25:0 offset26 (26)]

4. V-type (Векторные операции AltiVec):
   [31:26 opcode (6)] [25:21 vd (5)] [20:16 vs1 (5)] [15:11 vs2 (5)] [10:0 pad (11)]

5. VL-type (Векторная загрузка / Сохранение):
   [31:26 opcode (6)] [25:21 vd (5)] [20:16 rs1 (5)] [15:0 imm16 (16)]
```

### Таблица системы команд

| Мнемоника | Синтаксис | Opcode | Тип | Описание | Такты |
|---|---|---|---|---|:---:|
| `nop` | `nop` | `0x00` | R | Нет операции | 3 |
| `add` | `add rD, rA, rB` | `0x01` | R | `rD = rA + rB` | 4 |
| `sub` | `sub rD, rA, rB` | `0x02` | R | `rD = rA - rB` | 4 |
| `mullw` | `mullw rD, rA, rB` | `0x03` | R | `rD = rA * rB` (32 бита) | 4 |
| `divw` | `divw rD, rA, rB` | `0x04` | R | `rD = rA // rB` | 4 |
| `modw` | `modw rD, rA, rB` | `0x05` | R | `rD = rA % rB` | 4 |
| `and` | `and rD, rA, rB` | `0x06` | R | `rD = rA & rB` | 4 |
| `or` | `or rD, rA, rB` | `0x07` | R | `rD = rA \| rB` (псевдокод `mr rD, rA`) | 4 |
| `xor` | `xor rD, rA, rB` | `0x08` | R | `rD = rA ^ rB` | 4 |
| `slw` | `slw rD, rA, rB` | `0x09` | R | Логический сдвиг влево на значение регистра | 4 |
| `srw` | `srw rD, rA, rB` | `0x0A` | R | Логический сдвиг вправо на значение регистра | 4 |
| `sraw` | `sraw rD, rA, rB` | `0x0B` | R | Арифметический сдвиг вправо на значение регистра | 4 |
| `cmpw` | `cmpw rA, rB` | `0x0C` | R | Знаковое сравнение `rA - rB` $\rightarrow$ `Flags (Z, N)` | 4 |
| `cmplw` | `cmplw rA, rB` | `0x0D` | R | Беззнаковое сравнение `rA - rB` $\rightarrow$ `Flags (Z, N)` | 4 |
| `addis` | `addis rD, rA, SIMM` | `0x0E` | I | `rD = rA + (SIMM << 16)` (псевдокод `lis rD, SIMM`) | 4 |
| `addi` | `addi rD, rA, SIMM` | `0x10` | I | `rD = rA + SIMM` (псевдокод `li rD, SIMM`) | 4 |
| `subi` | `subi rD, rA, SIMM` | `0x11` | I | `rD = rA - SIMM` | 4 |
| `andi` | `andi rD, rA, UIMM` | `0x12` | I | `rD = rA & UIMM` | 4 |
| `ori` | `ori rD, rA, UIMM` | `0x13` | I | `rD = rA \| UIMM` | 4 |
| `cmpwi` | `cmpwi rA, SIMM` | `0x14` | I | Знаковое сравнение `rA - SIMM` $\rightarrow$ `Flags (Z, N)` | 4 |
| `slwi` | `slwi rD, rA, SH` | `0x15` | I | Сдвиг влево на константу `SH` | 4 |
| `srwi` | `srwi rD, rA, SH` | `0x16` | I | Логический сдвиг вправо на константу `SH` | 4 |
| `srawi` | `srawi rD, rA, SH` | `0x17` | I | Арифметический сдвиг вправо на константу `SH` | 4 |
| `lwz` | `lwz rD, d(rA)` | `0x18` | I | Чтение 32-битного слова: `rD = MEM[rA + d]` | 5 |
| `lbz` | `lbz rD, d(rA)` | `0x19` | I | Чтение байта без знака: `rD = MEM[rA + d]` | 5 |
| `stw` | `stw rS, d(rA)` | `0x20` | I | Запись слова в память: `MEM[rA + d] = rS` | 5 |
| `stb` | `stb rS, d(rA)` | `0x21` | I | Запись байта в память: `MEM[rA + d] = rS[7:0]` | 5 |
| `beq` | `beq label` | `0x28` | J/B | Переход на `PC + 4 + (sext(offset26) << 2)`, если $Z=1$ (равно) | 4 |
| `bne` | `bne label` | `0x29` | J/B | Переход на `PC + 4 + (sext(offset26) << 2)`, если $Z=0$ (не равно) | 4 |
| `blt` | `blt label` | `0x2A` | J/B | Переход на `PC + 4 + (sext(offset26) << 2)`, если $N=1$ (меньше) | 4 |
| `bge` | `bge label` | `0x2B` | J/B | Переход на `PC + 4 + (sext(offset26) << 2)`, если $N=0$ (больше или равно) | 4 |
| `ble` | `ble label` | `0x2C` | J/B | Переход на `PC + 4 + (sext(offset26) << 2)`, если $N=1 \lor Z=1$ | 4 |
| `bgt` | `bgt label` | `0x2D` | J/B | Переход на `PC + 4 + (sext(offset26) << 2)`, если $N=0 \land Z=0$ | 4 |
| `b` | `b target` | `0x30` | J/B | Безусловный переход: `PC = PC + 4 + (sext(offset26) << 2)` | 4 |
| `bl` | `bl target` | `0x31` | J/B | Вызов функции: `LR = PC + 4; PC = PC + 4 + (sext(offset26) << 2)` | 5 |
| `blr` | `blr` | `0x32` | R | Возврат из функции: `PC = LR` | 4 |
| `mflr` | `mflr rD` | `0x33` | R | Копирование link register в `rD` | 4 |
| `vadduwm`| `vadduwm vD, vA, vB`| `0x34`| V | Параллельное сложение 4-х слов | 4 |
| `vsubuwm`| `vsubuwm vD, vA, vB`| `0x35`| V | Параллельное вычитание 4-х слов | 4 |
| `vmuluwm`| `vmuluwm vD, vA, vB`| `0x36`| V | Параллельное умножение 4-х слов | 4 |
| `vdivuwm`| `vdivuwm vD, vA, vB`| `0x37`| V | Параллельное деление 4-х слов | 4 |
| `vcmpequw`|`vcmpequw vD, vA, vB`| `0x38`| V | Параллельное сравнение 4-х слов | 4 |
| `lvx` | `lvx vD, d(rA)` | `0x39` | VL | Векторная загрузка 128 бит (4 последовательных слова) | 6 |
| `stvx` | `stvx vS, d(rA)` | `0x3A` | VL | Векторное сохранение 128 бит (4 последовательных слова)| 6 |
| `mtlr` | `mtlr rS` | `0x3B` | R | Копирование `rS` в link register | 4 |
| `trap` | `trap` | `0x3F` | R | Останов симулятора (`self.halted = True`) | 3 |

---

## Схема процессора и Control Unit

### DataPath
![DataPath](scheme/datapath.png)

### Control Unit
![Control Unit](scheme/control_unit.png)

### Scalar Register File
![SRF](scheme/scalar_rf.png)

### Vector Register File
![VRF](scheme/vector_rf.png)

### Узлы и имена сигналов по схемам
* **DataPath (скалярный тракт и поток управления):**
  * Регистры `PC` (`PC_EN`, `PC_OUT`), `AR` (`AR_EN`, `MEM_ADDR`), `IR` (`IR_EN`, `Opcode`, `RA/RB/RD`, `VA/VB/VD`, `IR_IMM`), `LR` (`LR_EN`, `RET_ADDR`, `blr Target`), `Flags (Z, N)` (`FLAGS_WE`, `CMP_RES`).
  * Мультиплексоры `MUX_PC` (`PC_SEL`), `MUX_AR` (`AR_SEL`), `MUX_LR` (`LR_SEL`), `MUX_SRF` (`SRF_SEL`), `MUX_SALU_A` (`SALU_A_SEL`), `MUX_SALU_B` (`SALU_B_SEL`).
  * `Scalar RF (r0–r31)` (`Scalar Address Decoder`, `SRF_WE`, `RA/RB/RD`, `SRF_WB`, `RS1_SEL`, `RS2_SEL`, `EN1–EN31`, `MUX_RS1`, `MUX_RS2`) и `SALU` (`SALU_OP`, `SALU_OUT`, `CMP_RES`).
* **DataPath (векторный тракт):** `Vector RF (v0–v31)` (`Vector Address Decoder`, `VRF_WE[3:0]`, `VRA/VRB/VRD`, `VRF_WB`, `VRS1_SEL`, `VRS2_SEL`, `Lane 0..3`, `MUX_Lk_VRS1`, `MUX_Lk_VRS2`), `MUX_VRF` (`VRF_SEL`), `VALU` (`VALU_OP`, `VALU_OUT`), `MUX_VOUT (4-to-1)` (`VOUT_SEL`, `LANE0_VRS2..LANE3_VRS2`).
* **Control Unit:** `MAP_ROM` (`MAP_ADDR`), `MPC` (`MC_ADDR`, `MPC_RST`), `ADD (+1)`, `MUX_BR (2-в-1)` (`Flag Status`, `MPC + 1`, `NEXT_MC_ADDR`), `MUX_MPC (2-в-1)` (`SEQ_OP`, `MAP_ADDR`), `ROM` (`Signals`, `COND_SEL`, `SEQ_OP`, `MPC_RST`, `NEXT_MC_ADDR`), `MUX_COND` (`COND_SEL`, `0`, `Z, N`, `1`, `Flag Status`).

### Формат микроинструкции и особенности реализации моделирования
* Управляющая память (`ROM`) имеет 256 ячеек, каждая из которых хранит одну микроинструкцию фиксированной ширины (**50 бит**). Каждая микроинструкция напрямую задаёт управляющие сигналы тракта данных, памяти и секвенсора.
* На каждом такте `ControlUnit.step()` считывает `uop = ROM[MPC]`, выполняет микрооперации текущего такта, проверяет условие в `MUX_COND`, обновляет разрешённые регистры и через `MUX_BR (2-в-1)` $\to$ `MUX_MPC (2-в-1)` $\to$ `MPC` (со сбросом `MPC_RST`) выбирает следующий адрес `MPC`.
* Память реализована как разреженное 32-битное пространство (`SparseMemory`), ввод-вывод - через буферы `io_input_buffer` и `io_output_buffer`. Останов симуляции происходит при `HALT_EN=1` (`trap`) либо по достижении `--limit`.

#### Структура микроинструкции (50 бит)

```text
+-------------------------------------------------------+----------+--------+---------+------------+
|                    Signals (37 бит)                   | COND_SEL | SEQ_OP | MPC_RST | NEXT_MADDR |
| Scalar(13) | Flow(10) | Memory(4) | Vector(10)        |  (3 б.)  | (1 б.) |  (1 б.) |   (8 б.)   |
+-----+------+----------+-----------+-------------------+----+-----+---+----+----+----+-----+------+
      |                                                      |         |         |          |
      ▼                                                      ▼         ▼         ▼          ▼
  DataPath / Memory                                      MUX_COND   MUX_MPC    MPC       MUX_BR
```

После выборки из `ROM` слово расходится по следующим полям:

1. **`Signals` (биты `[49:13]`, 37 бит $\to$ в `DataPath` и `Memory`):**
   * **Scalar DataPath (`[49:37]`, 13 бит):**
     * `SALU_A_SEL` (2 бита): `00 = NONE`, `01 = RS1`, `10 = PC_OUT`;
     * `SALU_B_SEL` (2 бита): `00 = NONE`, `01 = RS2`, `10 = IR_IMM`;
     * `SALU_OP` (5 бит): код операции АЛУ (`NOP`, `PASS_A`, `PASS_B`, `ADD`..`ADDIS`);
     * `SRF_SEL` (2 бита): `00 = SALU_OUT`, `01 = RDATA`, `10 = RET_ADDR`;
     * `SRF_WE` (1 бит): разрешение записи в `Scalar RF`;
     * `FLAGS_WE` (1 бит): обновление регистров `Flags (Z, N)`.
   * **Flow Control (`[36:27]`, 10 бит):**
     * `IR_EN` (1 бит): запись инструкции в `IR`;
     * `PC_SEL` (2 бита): `00 = PC_PLUS_4`, `01 = BRANCH_TARGET`, `10 = BLR_TARGET`;
     * `PC_EN` (1 бит): разрешение записи в `PC`;
     * `LR_SEL` (1 бит): `0 = PC_OUT`, `1 = RS1`;
     * `LR_EN` (1 бит): разрешение записи в `LR`;
     * `AR_SEL` (2 бита): `00 = PC_OUT`, `01 = DATA_ADDR`, `10 = AR_PLUS_4`;
     * `AR_EN` (1 бит): разрешение записи в `AR`;
     * `HALT_EN` (1 бит): останов симулятора (`trap`).
   * **Memory (`[26:23]`, 4 бита):**
     * `MEM_READ` (1 бит), `MEM_WRITE` (1 бит);
     * `MEM_SIZE` (1 бит): `0 = BYTE`, `1 = WORD`;
     * `WDATA_SEL` (1 бит): `0 = STB_STW_DATA`, `1 = SPLITTED_DATA`.
   * **Vector DataPath (`[22:13]`, 10 бит):**
     * `VALU_OP` (3 бита): `000 = NONE`, `001 = VADD`, `010 = VSUB`, `011 = VMUL`, `100 = VDIV`, `101 = VCMP`;
     * `VRF_SEL` (1 бит): `0 = VALU_OUT`, `1 = RDATA` (32-битный `RDATA` дублируется на 4 дорожки `MUX_VRF`);
     * `VRF_WE[3:0]` (4 бита): по-дорожечная маска записи `Lane 0..3` (`1111` для `VADD..VCMP`, `0001..1000` для `lvx`);
     * `VOUT_SEL` (2 бита): выбор дорожки `0..3` на `MUX_VOUT (4-to-1)` при `stvx`.
2. **`COND_SEL` (биты `[12:10]`, 3 бита $\to$ в `MUX_COND`):**
   * `000 = NONE (0)`, `001 = EQ` ($Z$), `010 = NE` ($\neg Z$), `011 = LT` ($N$), `100 = GE` ($\neg N$), `101 = LE` ($N \lor Z$), `110 = GT` ($\neg N \land \neg Z$), `111 = UNCOND (1)`.
3. **`SEQ_OP` (бит `[9]`, 1 бит $\to$ в `MUX_MPC`):**
   * `0` - выход `MUX_BR` (`MPC + 1` или `NEXT_MADDR` по `Flag Status`); `1` - `MAP_ADDR` из `MAP_ROM`.
4. **`MPC_RST` (бит `[8]`, 1 бит $\to$ сброс `MPC`):**
   * `1` - синхронный сброс `MPC <= 0x00` (`FETCH`); `0` - загрузка с `MUX_MPC`.
5. **`NEXT_MADDR` (биты `[7:0]`, 8 бит $\to$ в `MUX_BR`):**
   * Целевой адрес перехода в управляющей памяти `ROM` (`0x00–0xFF`).

#### Пример кодирования команды `add` в `ROM`
Команда `add` (`Opcode = 0x01`) через `MAP_ROM` переходит на адрес `0x04` и исполняется за два такта (`ADD_EX` и `ADD_WB`):
* `ROM[0x04]` (`ADD_EX`): `SALU_A_SEL=01 (RS1)`, `SALU_B_SEL=01 (RS2)`, `SALU_OP=ADD`, `SRF_WE=0`, `COND_SEL=000 (NONE)` $\to$ `MPC + 1`.
* `ROM[0x05]` (`ADD_WB`): `SALU_A_SEL=01 (RS1)`, `SALU_B_SEL=01 (RS2)`, `SALU_OP=ADD`, `SRF_SEL=00 (SALU_OUT)`, `SRF_WE=1`, `MPC_RST=1` $\to$ `0x00`.

### Таблица микрокода

#### Часть А: Общие циклы (Выборка, Декод, NOP, TRAP)

| Адрес `MPC` | Метка | Такт | Активные управляющие сигналы (`ROM`) | Переход | Описание действия |
| :---: | :--- | :---: | :--- | :--- | :--- |
| **`0x00`** | `FETCH` | 1 | `AR_SEL=PC_OUT, AR_EN=1, MEM_READ=1, MEM_SIZE=WORD, IR_EN=1, PC_SEL=PC_PLUS_4, PC_EN=1` | `MPC + 1` | Чтение команды `IR <= MEM[PC]`, инкремент `PC <= PC + 4` |
| **`0x01`** | `DECODE` | 2 | `SEQ_OP=1` | `MAP_ADDR` | Переход по опкоду из `MAP_ROM` на старт микропрограммы |
| **`0x02`** | `NOP_END` | 3 | `MPC_RST=1` | `0x00` | **nop** (3 такта): переход к следующей команде |
| **`0x03`** | `TRAP` | 3 | `HALT_EN=1, COND_SEL=UNCOND, NEXT_MADDR=0x03` | `0x03` | **trap** (3 такта): останов процессора (`self.halted = True`) |

#### Часть B: Скалярные команды R-типа и `addis` (4 такта)

| Адрес `MPC` | Команда / Метка | Такт | Активные сигналы | Переход | Действие |
| :---: | :--- | :---: | :--- | :--- | :--- |
| **`0x04`** | `ADD_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=ADD` | `MPC + 1` | **add**: `RS1 + RS2` |
| **`0x05`** | `ADD_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=ADD, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись результата в `rD` |
| **`0x06`** | `SUB_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=SUB` | `MPC + 1` | **sub**: `RS1 - RS2` |
| **`0x07`** | `SUB_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=SUB, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |
| **`0x08`** | `MULLW_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=MUL` | `MPC + 1` | **mullw**: `RS1 * RS2` |
| **`0x09`** | `MULLW_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=MUL, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |
| **`0x0A`** | `DIVW_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=DIV` | `MPC + 1` | **divw**: `RS1 // RS2` |
| **`0x0B`** | `DIVW_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=DIV, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |
| **`0x0C`** | `MODW_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=MOD` | `MPC + 1` | **modw**: `RS1 % RS2` |
| **`0x0D`** | `MODW_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=MOD, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |
| **`0x0E`** | `AND_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=AND` | `MPC + 1` | **and**: `RS1 & RS2` |
| **`0x0F`** | `AND_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=AND, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |
| **`0x10`** | `OR_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=OR` | `MPC + 1` | **or**: `RS1 \| RS2` |
| **`0x11`** | `OR_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=OR, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |
| **`0x12`** | `XOR_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=XOR` | `MPC + 1` | **xor**: `RS1 ^ RS2` |
| **`0x13`** | `XOR_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=XOR, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |
| **`0x14`** | `SLW_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=LSL` | `MPC + 1` | **slw**: `RS1 << RS2` |
| **`0x15`** | `SLW_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=LSL, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |
| **`0x16`** | `SRW_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=LSR` | `MPC + 1` | **srw**: `RS1 >> RS2` (лог.) |
| **`0x17`** | `SRW_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=LSR, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |
| **`0x18`** | `SRAW_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=ASR` | `MPC + 1` | **sraw**: `RS1 >>> RS2` (арифм.) |
| **`0x19`** | `SRAW_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=ASR, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |
| **`0x1A`** | `CMPW_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=CMP` | `MPC + 1` | **cmpw**: знаковое сравнение |
| **`0x1B`** | `CMPW_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=CMP, FLAGS_WE=1, MPC_RST=1` | `0x00` | Фиксация флагов `Z, N` |
| **`0x1C`** | `CMPLW_EX`| 3 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=CMPL` | `MPC + 1` | **cmplw**: беззнаковое сравнение |
| **`0x1D`** | `CMPLW_WB`| 4 | `SALU_A_SEL=RS1, SALU_B_SEL=RS2, SALU_OP=CMPL, FLAGS_WE=1, MPC_RST=1` | `0x00` | Фиксация флагов `Z, N` |
| **`0x1E`** | `ADDIS_EX`| 3 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=ADDIS` | `MPC + 1` | **addis**: `RS1 + (SIMM << 16)` |
| **`0x1F`** | `ADDIS_WB`| 4 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=ADDIS, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |

#### Часть C: Скалярные команды I-типа (4 такта)

| Адрес `MPC` | Команда / Метка | Такт | Активные сигналы | Переход | Действие |
| :---: | :--- | :---: | :--- | :--- | :--- |
| **`0x20`** | `ADDI_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=ADD` | `MPC + 1` | **addi**: `RS1 + SIMM` |
| **`0x21`** | `ADDI_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=ADD, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |
| **`0x22`** | `SUBI_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=SUB` | `MPC + 1` | **subi**: `RS1 - SIMM` |
| **`0x23`** | `SUBI_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=SUB, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |
| **`0x24`** | `ANDI_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=AND` | `MPC + 1` | **andi**: `RS1 & UIMM` |
| **`0x25`** | `ANDI_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=AND, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |
| **`0x26`** | `ORI_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=OR` | `MPC + 1` | **ori**: `RS1 \| UIMM` |
| **`0x27`** | `ORI_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=OR, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |
| **`0x28`** | `CMPWI_EX`| 3 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=CMP` | `MPC + 1` | **cmpwi**: сравнение `RS1 - SIMM` |
| **`0x29`** | `CMPWI_WB`| 4 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=CMP, FLAGS_WE=1, MPC_RST=1` | `0x00` | Фиксация флагов `Z, N` |
| **`0x2A`** | `SLWI_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=LSL` | `MPC + 1` | **slwi**: `RS1 << SH` |
| **`0x2B`** | `SLWI_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=LSL, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |
| **`0x2C`** | `SRWI_EX` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=LSR` | `MPC + 1` | **srwi**: `RS1 >> SH` |
| **`0x2D`** | `SRWI_WB` | 4 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=LSR, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |
| **`0x2E`** | `SRAWI_EX`| 3 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=ASR` | `MPC + 1` | **srawi**: `RS1 >>> SH` |
| **`0x2F`** | `SRAWI_WB`| 4 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=ASR, SRF_SEL=SALU_OUT, SRF_WE=1, MPC_RST=1` | `0x00` | Запись в `rD` |

#### Часть D: Скалярный доступ к памяти / MMIO (5 тактов)

| Адрес `MPC` | Команда / Метка | Такт | Активные сигналы | Переход | Действие |
| :---: | :--- | :---: | :--- | :--- | :--- |
| **`0x30`** | `LWZ_ADDR`| 3 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=ADD, AR_SEL=DATA_ADDR, AR_EN=1` | `MPC + 1` | **lwz**: `AR <= RS1 + d` |
| **`0x31`** | `LWZ_MEM` | 4 | `MEM_READ=1, MEM_SIZE=WORD` | `MPC + 1` | Чтение 32-бит слова из RAM / MMIO в `RDATA` |
| **`0x32`** | `LWZ_WB` | 5 | `SRF_SEL=RDATA, SRF_WE=1, MPC_RST=1` | `0x00` | Запись `RDATA` в `rD` |
| **`0x33`** | `LBZ_ADDR`| 3 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=ADD, AR_SEL=DATA_ADDR, AR_EN=1` | `MPC + 1` | **lbz**: `AR <= RS1 + d` |
| **`0x34`** | `LBZ_MEM` | 4 | `MEM_READ=1, MEM_SIZE=BYTE` | `MPC + 1` | Чтение байта без знака в `RDATA` |
| **`0x35`** | `LBZ_WB` | 5 | `SRF_SEL=RDATA, SRF_WE=1, MPC_RST=1` | `0x00` | Запись байта из `RDATA` в `rD` |
| **`0x36`** | `STW_ADDR`| 3 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=ADD, AR_SEL=DATA_ADDR, AR_EN=1` | `MPC + 1` | **stw**: `AR <= RS1 + d` |
| **`0x37`** | `STW_MEM` | 4 | `WDATA_SEL=STB_STW_DATA, MEM_SIZE=WORD, MEM_WRITE=1` | `MPC + 1` | Запись слова из `rS` (поле `RD`) в RAM / MMIO |
| **`0x38`** | `STW_END` | 5 | `MPC_RST=1` | `0x00` | Завершение записи |
| **`0x39`** | `STB_ADDR`| 3 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=ADD, AR_SEL=DATA_ADDR, AR_EN=1` | `MPC + 1` | **stb**: `AR <= RS1 + d` |
| **`0x3A`** | `STB_MEM` | 4 | `WDATA_SEL=STB_STW_DATA, MEM_SIZE=BYTE, MEM_WRITE=1` | `MPC + 1` | Запись младшего байта `rS[7:0]` (поле `RD`) |
| **`0x3B`** | `STB_END` | 5 | `MPC_RST=1` | `0x00` | Завершение записи |

#### Часть E: Ветвления, переходы и работа с `LR` (4–5 тактов)

| Адрес `MPC` | Команда / Метка | Такт | Активные сигналы | Переход | Действие |
| :---: | :--- | :---: | :--- | :--- | :--- |
| **`0x40`** | `BEQ_CHK` | 3 | `COND_SEL=EQ, NEXT_MADDR=0x4C` | `0x4C` / `0x41` | **beq**: при $Z=1 \to$ `0x4C`, иначе `MPC + 1` |
| **`0x41`** | `BEQ_NO` | 4 | `MPC_RST=1` | `0x00` | Условие ложно, возврат на выборку |
| **`0x42`** | `BNE_CHK` | 3 | `COND_SEL=NE, NEXT_MADDR=0x4C` | `0x4C` / `0x43` | **bne**: при $Z=0 \to$ `0x4C`, иначе `MPC + 1` |
| **`0x43`** | `BNE_NO` | 4 | `MPC_RST=1` | `0x00` | Условие ложно |
| **`0x44`** | `BLT_CHK` | 3 | `COND_SEL=LT, NEXT_MADDR=0x4C` | `0x4C` / `0x45` | **blt**: при $N=1 \to$ `0x4C`, иначе `MPC + 1` |
| **`0x45`** | `BLT_NO` | 4 | `MPC_RST=1` | `0x00` | Условие ложно |
| **`0x46`** | `BGE_CHK` | 3 | `COND_SEL=GE, NEXT_MADDR=0x4C` | `0x4C` / `0x47` | **bge**: при $N=0 \to$ `0x4C`, иначе `MPC + 1` |
| **`0x47`** | `BGE_NO` | 4 | `MPC_RST=1` | `0x00` | Условие ложно |
| **`0x48`** | `BLE_CHK` | 3 | `COND_SEL=LE, NEXT_MADDR=0x4C` | `0x4C` / `0x49` | **ble**: при $N \lor Z \to$ `0x4C`, иначе `MPC + 1` |
| **`0x49`** | `BLE_NO` | 4 | `MPC_RST=1` | `0x00` | Условие ложно |
| **`0x4A`** | `BGT_CHK` | 3 | `COND_SEL=GT, NEXT_MADDR=0x4C` | `0x4C` / `0x4B` | **bgt**: при $\neg N \land \neg Z \to$ `0x4C`, иначе `MPC + 1` |
| **`0x4B`** | `BGT_NO` | 4 | `MPC_RST=1` | `0x00` | Условие ложно |
| **`0x4C`** | `BR_TAKEN`| 4 | `SALU_A_SEL=PC_OUT, SALU_B_SEL=IR_IMM, SALU_OP=ADD, PC_SEL=BRANCH_TARGET, PC_EN=1, MPC_RST=1` | `0x00` | Общий шаг перехода: `PC <= PC_OUT + offset` |
| **`0x4E`** | `B_PREP` | 3 | `SALU_A_SEL=PC_OUT, SALU_B_SEL=IR_IMM, SALU_OP=ADD` | `MPC + 1` | **b** (4 такта): подготовка `Target` |
| **`0x4F`** | `B_EXEC` | 4 | `SALU_A_SEL=PC_OUT, SALU_B_SEL=IR_IMM, SALU_OP=ADD, PC_SEL=BRANCH_TARGET, PC_EN=1, MPC_RST=1` | `0x00` | Безусловный переход: `PC <= Target` |
| **`0x50`** | `BL_SAVE` | 3 | `LR_SEL=PC_OUT, LR_EN=1` | `MPC + 1` | **bl** (5 тактов): `LR <= PC_OUT` (`PC_orig + 4`) |
| **`0x51`** | `BL_PREP` | 4 | `SALU_A_SEL=PC_OUT, SALU_B_SEL=IR_IMM, SALU_OP=ADD` | `MPC + 1` | Подготовка целевого адреса функции |
| **`0x52`** | `BL_EXEC` | 5 | `SALU_A_SEL=PC_OUT, SALU_B_SEL=IR_IMM, SALU_OP=ADD, PC_SEL=BRANCH_TARGET, PC_EN=1, MPC_RST=1` | `0x00` | Прыжок в подпрограмму: `PC <= Target` |
| **`0x53`** | `BLR_PREP`| 3 | `PC_SEL=BLR_TARGET` | `MPC + 1` | **blr** (4 такта): подача `LR` на `MUX_PC` |
| **`0x54`** | `BLR_EXEC`| 4 | `PC_SEL=BLR_TARGET, PC_EN=1, MPC_RST=1` | `0x00` | Возврат из функции: `PC <= LR` |
| **`0x55`** | `MFLR_PRP`| 3 | `SRF_SEL=RET_ADDR` | `MPC + 1` | **mflr** (4 такта): подача `RET_ADDR` на `MUX_SRF` |
| **`0x56`** | `MFLR_WB` | 4 | `SRF_SEL=RET_ADDR, SRF_WE=1, MPC_RST=1` | `0x00` | Запись: `rD <= LR` |
| **`0x57`** | `MTLR_PRP`| 3 | `LR_SEL=RS1` | `MPC + 1` | **mtlr** (4 такта): выбор шины `RS1` на `MUX_LR` |
| **`0x58`** | `MTLR_WB` | 4 | `LR_SEL=RS1, LR_EN=1, MPC_RST=1` | `0x00` | Запись: `LR <= RS1` |

#### Часть F: Векторная SIMD-арифметика (4 такта)

| Адрес `MPC` | Команда / Метка | Такт | Активные сигналы | Переход | Действие |
| :---: | :--- | :---: | :--- | :--- | :--- |
| **`0x60`** | `VADD_EX` | 3 | `VALU_OP=VADD` | `MPC + 1` | **vadduwm**: 4-слотовое сложение |
| **`0x61`** | `VADD_WB` | 4 | `VALU_OP=VADD, VRF_SEL=VALU_OUT, VRF_WE=1111, MPC_RST=1` | `0x00` | Запись 128 бит в `vD` |
| **`0x62`** | `VSUB_EX` | 3 | `VALU_OP=VSUB` | `MPC + 1` | **vsubuwm**: 4-слотовое вычитание |
| **`0x63`** | `VSUB_WB` | 4 | `VALU_OP=VSUB, VRF_SEL=VALU_OUT, VRF_WE=1111, MPC_RST=1` | `0x00` | Запись в `vD` |
| **`0x64`** | `VMUL_EX` | 3 | `VALU_OP=VMUL` | `MPC + 1` | **vmuluwm**: 4-слотовое умножение |
| **`0x65`** | `VMUL_WB` | 4 | `VALU_OP=VMUL, VRF_SEL=VALU_OUT, VRF_WE=1111, MPC_RST=1` | `0x00` | Запись в `vD` |
| **`0x66`** | `VDIV_EX` | 3 | `VALU_OP=VDIV` | `MPC + 1` | **vdivuwm**: 4-слотовое деление |
| **`0x67`** | `VDIV_WB` | 4 | `VALU_OP=VDIV, VRF_SEL=VALU_OUT, VRF_WE=1111, MPC_RST=1` | `0x00` | Запись в `vD` |
| **`0x68`** | `VCMP_EX` | 3 | `VALU_OP=VCMP` | `MPC + 1` | **vcmpequw**: 4-слотовое сравнение |
| **`0x69`** | `VCMP_WB` | 4 | `VALU_OP=VCMP, VRF_SEL=VALU_OUT, VRF_WE=1111, MPC_RST=1` | `0x00` | Запись масок равенства в `vD` |

#### Часть G: Векторная память (`lvx`, `stvx` - 6 тактов)

| Адрес `MPC` | Команда / Метка | Такт | Активные сигналы | Переход | Действие |
| :---: | :--- | :---: | :--- | :--- | :--- |
| **`0x70`** | `LVX_W0` | 3 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=ADD, AR_SEL=DATA_ADDR, AR_EN=1, MEM_READ=1, MEM_SIZE=WORD, VRF_SEL=RDATA, VRF_WE=0001` | `MPC + 1` | **lvx**: `AR <= RS1 + d`, чтение слова 0 в `Lane 0` |
| **`0x71`** | `LVX_W1` | 4 | `AR_SEL=AR_PLUS_4, AR_EN=1, MEM_READ=1, MEM_SIZE=WORD, VRF_SEL=RDATA, VRF_WE=0010` | `MPC + 1` | `AR <= AR + 4`, чтение слова 1 в `Lane 1` |
| **`0x72`** | `LVX_W2` | 5 | `AR_SEL=AR_PLUS_4, AR_EN=1, MEM_READ=1, MEM_SIZE=WORD, VRF_SEL=RDATA, VRF_WE=0100` | `MPC + 1` | `AR <= AR + 4`, чтение слова 2 в `Lane 2` |
| **`0x73`** | `LVX_W3` | 6 | `AR_SEL=AR_PLUS_4, AR_EN=1, MEM_READ=1, MEM_SIZE=WORD, VRF_SEL=RDATA, VRF_WE=1000, MPC_RST=1` | `0x00` | `AR <= AR + 4`, чтение слова 3 в `Lane 3`, выход |
| **`0x74`** | `STVX_W0`| 3 | `SALU_A_SEL=RS1, SALU_B_SEL=IR_IMM, SALU_OP=ADD, AR_SEL=DATA_ADDR, AR_EN=1, VOUT_SEL=0, WDATA_SEL=SPLITTED_DATA, MEM_SIZE=WORD, MEM_WRITE=1` | `MPC + 1` | **stvx**: `AR <= RS1 + d`, запись `Lane 0` |
| **`0x75`** | `STVX_W1`| 4 | `AR_SEL=AR_PLUS_4, AR_EN=1, VOUT_SEL=1, WDATA_SEL=SPLITTED_DATA, MEM_SIZE=WORD, MEM_WRITE=1` | `MPC + 1` | `AR <= AR + 4`, запись `Lane 1` |
| **`0x76`** | `STVX_W2`| 5 | `AR_SEL=AR_PLUS_4, AR_EN=1, VOUT_SEL=2, WDATA_SEL=SPLITTED_DATA, MEM_SIZE=WORD, MEM_WRITE=1` | `MPC + 1` | `AR <= AR + 4`, запись `Lane 2` |
| **`0x77`** | `STVX_W3`| 6 | `AR_SEL=AR_PLUS_4, AR_EN=1, VOUT_SEL=3, WDATA_SEL=SPLITTED_DATA, MEM_SIZE=WORD, MEM_WRITE=1, MPC_RST=1` | `0x00` | `AR <= AR + 4`, запись `Lane 3`, выход |

---

## Транслятор и компоновщик

### Архитектура транслятора (`src/translator/translator.py`)
Преобразует исходный текст `.asm` в перемещаемый объектный модуль `ObjectModule` (JSON-файл `.o`) с раздельными буферами `text_bytes` и `data_bytes`, таблицами символов и релокаций:
1. **Препроцессор (`preprocessor.py`):**
   * Удаление комментариев (`#`, `;`) и пустых строк.
   * Подстановка констант `.equ` / `.set` / `%define`.
   * Условная компиляция `.ifdef` / `%ifdef` ... `.endif` / `%endif`.
   * Раскрытие макросов `.macro` / `%macro` с параметрами.
   * Операторы выделения старших и младших 16 бит констант `@h(...)` и `@l(...)`.
2. **Разделение секций:**
   * Все строки классифицируются по секциям `.text` и `.data`; обе секции нумеруются независимо от смещения `0`.
3. **Первый проход (Pass 1):**
   * Вычисление смещений символов (`symbols` и `symbol_sections`).
   * Учёт реальной длины строк `.pstr` после декодирования экранированных символов.
   * Выравнивание директив `.word` (и меток перед ними) по 4 байтам.
4. **Второй проход (Pass 2):**
   * Генерация машинных слов в `text_bytes` и данных в `data_bytes`.
   * Формирование таблицы перемещений `relocations` (`ABS16`, `REL26`).

### Компоновщик (`src/linker.py`)
Линкер загружает произвольное число `.o`-файлов:
1. **Распределение адресов:** модуль с `.org` / `_start` ставится первым. Сначала подряд размещаются **все `.text` секции всех модулей**, затем - **все `.data` секции всех модулей** (с выравниванием по 4 байтам).
2. **Разрешение внешних ссылок:** глобальные символы `.globl` / `.global` связываются с внешними вызовами `.extern`.
3. **Применение релокаций:** `ABS16` и `REL26` патчатся в бинарный образ `image`.
4. **Вывод результатов:**
   * Бинарный файл машинного кода (`.bin`).
   * Отчёт `<binary_file>.dump` с таблицей символов и полным листингом.

### Полный цикл сборки и запуска
1. Создание объектных файлов:
   ```bash
   python -m src.translator <input_file.asm> [-o object_file.o]
   ```

**Входные данные**:
* `input_file.asm` - файл с исходным кодом программы на языке ассемблера.

**Выходные данные**:
* `object_file.o` - объектный JSON-файл.
* `<object_file>.preprocessed` - файл с исходным кодом после препроцессинга.

2. Компоновка объектных файлов:
   ```bash
   python -m src.linker <object_file.o> [lib.o] -o <binary_file.bin>
   ```

**Входные данные**:
* `object_file.o` - объектный JSON-файл.
* `lib.o` - объектный файл библиотеки с функциями для основной программы.

**Выходные данные**:
* `binary_file.bin` - исполняемый бинарный файл.
* `<binary_file>.dump` - файл с отчётом об использовании памяти, символьной таблицей и листингом.

3. Запуск бинарного файла:
   ```bash
   python -m src.machine <binary_file.bin> [--input input.txt] [--log [log_file.log]] [--debug] [--limit limit_ticks]
   ```

**Входные данные**:
* `binary_file.bin` - исполняемый бинарный файл.
* `input.txt` (опционально, `-i`/`--input`) - файл с входными данными, поступающими по адресу ввода.

**Выходные данные**:
* `log_file.log` (опционально, `-l`/`--log`) - файл с логами. Если `--log` указан без пути, лог выводится в `stderr`. Флаг `--debug` даёт подробный вывод по каждому такту. Флаг `--limit` устанавливает лимит на количество тактов.

---

## Тестирование

Тестирование организовано через интеграционные **Golden Tests** на базе `pytest` и `pyyaml`. Конфигурации тестов находятся в директории [golden](golden/). Модуль, запускающий тестирование, находится в [tests/test_golden.py](tests/test_golden.py).

### Набор реализованных алгоритмов

1. **[`hello.asm`](examples/hello.asm) / [`hello.yml`](golden/hello.yml)** - печать строки приветствия `Hello, World!` в формате `pstr` через раздельно скомпонованную библиотеку [`lib_io.asm`](examples/lib_io.asm).
2. **[`cat.asm`](examples/cat.asm) / [`cat.yml`](golden/cat.yml)** - вывод строки из STDIN в STDOUT через порты MMIO.
3. **[`hello_user_name.asm`](examples/hello_user_name.asm) / [`hello_user_name.yml`](golden/hello_user_name.yml)** - чтение имени пользователя из потока ввода, динамическое построение Pascal-строки и вывод приветствия `Hello, <name>!`.
4. **[`sort.asm`](examples/sort.asm) / [`sort.yml`](golden/sort.yml)** - сортировка пузырьком массива 32-битных знаковых чисел.
5. **[`double_prec.asm`](examples/double_prec.asm) / [`double_prec.yml`](golden/double_prec.yml)** - арифметика двойной точности: 64-битное сложение двух чисел $(A_{hi}:A_{lo}) + (B_{hi}:B_{lo})$ на 32-битных регистрах.
6. **[`collatz_length.asm`](examples/collatz_length.asm) / [`collatz_length.yml`](golden/collatz_length.yml) (Вариант `alg2`)** - вычисление длины последовательности Коллатца для заданного числа $N$ ($N \to N/2$ при чётном, $N \to 3N+1$ при нечётном).
7. **[`infix_to_rpn.asm`](examples/infix_to_rpn.asm) / [`infix_to_rpn.yml`](golden/infix_to_rpn.yml) (Вариант `alg2`)** - трансляция инфиксного математического выражения со скобками и приоритетами операций в обратную польскую нотацию (RPN) по алгоритму Дейкстры «сортировочная станция».
8. **[`pairwise_add_sub.asm`](examples/pairwise_add_sub.asm) / [`pairwise_add_sub.yml`](golden/pairwise_add_sub.yml) (Вариант `vector`)** - вычисление сумм и разностей пар чисел и вывод в порядке: `sum0, diff0, sum1, diff1`.

### Формат конфигурации golden-тестов (`golden/*.yml`)

| Поле | Назначение |
|---|---|
| `in_source` | Исходный текст основной программы на языке ассемблера |
| `in_source_lib` | *(опционально)* Исходный текст библиотечного модуля (например, `lib_io.asm`) для проверки раздельной трансляции и компоновки |
| `in_stdin` | *(опционально)* Строка входного потока, загружаемая в буфер `STDIN_DATA` |
| `out_code` | Бинарный образ машинного кода (`!!binary`), полученный после компоновки |
| `out_code_hex` | Текстовый листинг формата `<addr> - <HEXCODE> - <инструкция с аргументами и меткой>` (для секций `.data` выводится `.DATA`) |
| `out_stdout` | Сводка и стандартный вывод программы: число строк кода (`source LoC`), слов в образе (`code instr`), текст из `STDOUT_DATA`, счётчики `instr` и `ticks` |
| `out_log` | Сжатый потактовый журнал работы процессора |

---

### Формат и правила сжатия журнала работы (`out_log`)

Журнал моделирует работу процессора на уровне микротактов и событий ввода-вывода и включает записи следующих типов:
* `TICK: <n> MPC: <hex> PC: <hex> IR: <hex> AR: <hex> LR: <hex> [<OPCODE>] Z: <0|1> N: <0|1> R: {...} V: {...}` - состояние регистров и флагов на такте;
* `CALL: <name>(r3=...)` / `RETURN: <name> -> r3=...` - вход и выход при вызове функций из внешних (библиотечных) модулей;
* `INPUT: '<ch>' (<code>) from port 0xFFFF0000` (либо `EOF (-1)`) - чтение токена из `STDIN_DATA`;
* `OUTPUT: '<ch>' (<code>) to port 0xFFFF0004 | buffer: '...'` - запись символа в `STDOUT_DATA`;
* `HALT: instruction TRAP executed at PC=... (ticks: ...)` и `output_buffer: '...'` - останов процессора и итоговый буфер вывода.

Чтобы журналы оставались компактными и читаемыми без потери значимой информации, применяются 4 правила сжатия:
1. **Только ненулевые регистры:** в полях `R: {...}` и `V: {...}` выводятся только скалярные регистры и 128-битные векторы с ненулевыми значениями.
2. **Фильтрация холостых тактов:** микротакты, на которых ни один видимый регистр, адрес, инструкция или флаг не изменились по сравнению с предыдущим тактом (например, `DECODE`, `_EX`, `_PRP`), не выводятся.
3. **Сворачивание библиотечных вызовов:** по диапазонам адресов `.text` внешних модулей (`Library .text ranges` из отчёта линкера) `ControlUnit` автоматически определяет вызовы функций из других модулей (с поддержкой вложенных вызовов по стеку `BL`/`BLR`) и заменяет их потактовую трассировку на пару `CALL` / `RETURN`, сохраняя все события `INPUT:` и `OUTPUT:`.
4. **Схлопывание циклов (`collapse_loops`):** повторяющиеся подряд от 3 и более раз последовательности инструкций без операций ввода-вывода сворачиваются до **первой итерации** и строки-сводки вида `... [loop of N instructions repeated K more times (M log lines omitted)] ...`.

---

## Векторное ускорение: сравнение производительности

Для оценки эффективности SIMD-расширения `vector` проведено сравнение скалярной и векторной реализации поэлементного сложения и вычитания четырех пар 32-битных чисел (`pairwise_add_sub`):

### Скалярная реализация (4 итерации цикла):
```assembly
calculate_loop:
    cmpw r17, r16
    bge print_results

    add r4, r20, r18
    lwz r5, 0(r4)
    add r4, r21, r18
    lwz r6, 0(r4)

    add r7, r5, r6
    sub r8, r5, r6

    add r4, r22, r19
    stw r7, 0(r4)
    stw r8, 4(r4)

    addi r19, r19, 8
    addi r18, r18, 4
    addi r17, r17, 1
    b calculate_loop
```

### Векторная реализация (1 итерация цикла):
```assembly
calculate_loop:
    cmpw r17, r16
    bge print_results

    add r4, r19, r18
    lvx v0, 0(r4)
    add r4, r20, r18
    lvx v1, 0(r4)
    vadduwm v2, v0, v1
    vsubuwm v3, v0, v1

    add r4, r21, r18
    stvx v2, 0(r4)
    add r4, r22, r18
    stvx v3, 0(r4)

    addi r17, r17, 4
    addi r18, r18, 16
    b calculate_loop
```

### Сравнительная таблица производительности:

| Метрика | Скалярный алгоритм | Векторный AltiVec | Ускорение (Speedup) |
|---|:---:|:---:|:---:|
| Выполненных инструкций | 60 | 15 | **4.00x** |
| Затрачено тактов симулятора | 256 | 68 | **3.76x** |
| Число инструкций доступа к памяти | 16 (8 `lwz`, 8 `stw`) | 4 (2 `lvx`, 2 `stvx`) | **4.00x** |

**Вывод:** использование SIMD-инструкций AltiVec сокращает число выполняемых инструкций и команд обращения к памяти в **4 раза**, обеспечивая **3.76-кратный прирост производительности по тактам**.

---

## Запуск и воспроизведение результатов

### Установка окружения
```bash
python -m pip install --upgrade pip
pip install pytest pyyaml ruff mypy
```

### Статический анализ
```bash
ruff check src tests
ruff format --check src tests
mypy src tests
```

### Запуск тестов
```bash
python -m pytest -v
```

### Сборка и запуск программы
```bash
python -m src.translator examples/hello.asm -o out/hello.o
python -m src.translator examples/lib_io.asm -o out/lib_io.o
python -m src.linker out/hello.o out/lib_io.o -o out/hello.bin
python -m src.machine out/hello.bin
```
