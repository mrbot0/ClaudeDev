"""`mem-budget.py`: memoria usata da un firmware, letta dalla mappa di GNU ld."""
import os
import time

import pytest

from avt import membudget
from avt.errors import AvtError

SCRIPT = "skills/embedded-iot/scripts/mem-budget.py"

HEAD = """\
Archive member included to satisfy reference by file (symbol)

/opt/gcc/lib/libc_nano.a(lib_a-exit.o)
                              /opt/gcc/lib/crt0.o (exit)

Discarded input sections

 .text          0x0000000000000000        0x0 build/main.o
 .text.HAL_DeInit
                0x0000000000000000    0x99999 build/stm32f1xx_hal.o

Memory Configuration

Name             Origin             Length             Attributes
RAM              0x0000000020000000 0x0000000000005000 xrw
FLASH            0x0000000008000000 0x0000000000010000 xr
*default*        0x0000000000000000 0xffffffffffffffff

Linker script and memory map

LOAD build/main.o
START GROUP
LOAD /opt/gcc/lib/libc_nano.a
END GROUP
                0x0000000020005000                _estack = (ORIGIN (RAM) + LENGTH (RAM))
                0x0000000000000200                _Min_Heap_Size = 0x200
                0x0000000000000400                _Min_Stack_Size = 0x400
"""
FLASH_SECTIONS = """
.isr_vector     0x0000000008000000      0x10c
                0x0000000008000000                . = ALIGN (0x4)
 *(.isr_vector)
 .isr_vector    0x0000000008000000      0x10c build/startup_stm32f103xb.o
                0x0000000008000000                g_pfnVectors

.text           0x0000000008000110     0x8bf4
 *(.text)
 .text          0x0000000008000110       0x40 /opt/gcc/lib/crtbegin.o
 .text.HAL_RCC_OscConfig
                0x0000000008000150      0x4ee build/stm32f1xx_hal_rcc.o
                0x0000000008000150                HAL_RCC_OscConfig
 *fill*         0x000000000800063e        0x2\x20
 .text.main     0x0000000008000640     0x86c4 build/main.o

.rodata         0x0000000008008d04      0x1a0
 *(.rodata)
 .rodata.str1.4
                0x0000000008008d04      0x1a0 build/main.o

.ARM            0x0000000008008ea4        0x0
 *(.ARM.exidx*)
"""
DATA = """
.data           0x0000000020000000       0x70 load address 0x0000000008008ea4
                0x0000000020000000                _sdata = .
 *(.data)
 .data.SystemCoreClock
                0x0000000020000000       0x70 build/system_stm32f1xx.o
"""
BSS = """
.bss            0x0000000020000070      0x9a8 load address 0x0000000008008f14
                0x0000000020000070                __bss_start__ = .
 *(.bss)
 .bss           0x0000000020000070       0x1c /opt/gcc/lib/crtbegin.o
 .bss.rx_buffer
                0x000000002000008c      0x900 build/main.o
 COMMON         0x000000002000098c       0x8c build/stm32f1xx_hal.o
"""
STACK = """
._user_heap_stack
                0x0000000020000a18      0x600 load address 0x0000000008008f14
                0x0000000020000a18                . = ALIGN (0x8)
                [!provide]                        PROVIDE (end = .)
                0x0000000020000c18                . = (. + _Min_Heap_Size)
 *fill*         0x0000000020000a18      0x200\x20
                0x0000000020001018                . = (. + _Min_Stack_Size)
 *fill*         0x0000000020000c18      0x400\x20

/DISCARD/
 libc.a(*)
"""
TAIL = """
.ARM.attributes
                0x0000000000000000       0x29
 *(.ARM.attributes)
 .ARM.attributes
                0x0000000000000000       0x1d build/main.o
OUTPUT(build/app.elf elf32-littlearm)
LOAD linker stubs

.comment        0x0000000000000000       0x49
 .comment       0x0000000000000000       0x49 build/main.o

.debug_info     0x0000000000000000    0xfa1b2
 .debug_info    0x0000000000000000    0xfa1b2 build/main.o
"""
MAP = HEAD + FLASH_SECTIONS + DATA + BSS + STACK + TAIL


def check(root, text, limits=(), reserves=()):
    (root / "app.map").write_text(text, encoding="utf-8", newline="\n")
    return membudget.check(root, "app.map", list(limits), list(reserves))


def codes(result):
    return [d.code for d in result[1]]


def used(result):
    return {r["name"]: r["used"] for r in result[2]["regions"]}


def test_real_map(project_root):
    result = check(project_root, MAP, reserves=["RAM=0x400"])
    assert (result[0], codes(result)) == ("pass", [])
    # .data sta in tutte e due; .bss e lo stack no, anche se la mappa mostra un «load address»;
    # sezioni di debug e sezioni scartate non contano; *fill* è già nella dimensione di .text
    assert used(result) == {"RAM": 0x1018, "FLASH": 0x8f14}
    ram, flash = result[2]["regions"]
    assert (ram["reserved"], ram["limit"], ram["free"]) == (0x400, 0x5000, 0x5000 - 0x1418)
    assert flash["holes"] == 4  # tra .isr_vector e .text
    assert flash["sections"][0] == {"name": ".text", "bytes": 0x8bf4}
    assert {"name": ".data", "bytes": 0x70} in flash["sections"] and {"name": ".data", "bytes": 0x70} in ram["sections"]
    assert result[2]["not_loaded"] == [".ARM.attributes", ".comment", ".debug_info"]


def test_data_fills_program_memory_too(project_root):
    limit = f"FLASH={0x8f14 - 1}"
    result = check(project_root, MAP, limits=[limit])
    assert result[0] == "fail" and "MEMORY_OVER_BUDGET" in codes(result)
    without = MAP.replace(" load address 0x0000000008008ea4", "")
    assert check(project_root, without, limits=[limit])[0] == "pass"


def test_stack_is_declared_when_not_reserved(project_root):
    result = check(project_root, MAP)
    assert (result[0], codes(result), result[1][0].severity) == ("pass", ["STACK_NOT_COUNTED"], "warning")


@pytest.mark.parametrize("reserve,silent", [("RAM=1", True), ("RAM=0", False), ("FLASH=0", False), ("FLASH=1K", False)])
def test_only_a_reserve_in_ram_counts_as_stack(project_root, reserve, silent):
    result = check(project_root, MAP, reserves=[reserve])
    assert result[0] == "pass" and codes(result) == ([] if silent else ["STACK_NOT_COUNTED"])


def test_ram_without_attributes(project_root):
    """Gli attributi in MEMORY sono facoltativi: la RAM è dove si copiano i dati iniziali."""
    text = MAP.replace(" xrw\n", "\n").replace(" xr\n", "\n")
    assert codes(check(project_root, text, reserves=["RAM=1"])) == []
    assert codes(check(project_root, text, reserves=["FLASH=1"])) == ["STACK_NOT_COUNTED"]


def test_reserve_goes_over(project_root):
    result = check(project_root, MAP, reserves=["RAM=16K"])
    assert (result[0], codes(result)) == ("fail", ["MEMORY_OVER_BUDGET"])
    assert result[1][0].where == "RAM" and str(0x1018 + 16384) in result[1][0].message


@pytest.mark.parametrize("limit,status", [("FLASH=56%", "pass"), ("FLASH=55%", "fail"), ("FLASH=36K", "pass"),
                                          ("FLASH=35K", "fail"), ("FLASH=0x8f14", "pass"), ("FLASH=0x8f13", "fail"),
                                          ("FLASH=1M", "pass")])
def test_limits(project_root, limit, status):
    assert check(project_root, MAP, [limit], ["RAM=1"])[0] == status


def test_limit_never_exceeds_the_region(project_root):
    text = MAP.replace("0x0000000000010000 xr", "0x0000000000008000 xr")
    result = check(project_root, text, ["FLASH=1M"], ["RAM=1"])
    assert result[0] == "fail" and "MEMORY_OVER_BUDGET" in codes(result)


@pytest.mark.parametrize("limits,reserves", [
    (["FLASH"], []), (["FLASH=x"], []), (["FLASH=-1"], []), (["ROM=1K"], []), (["FLASH=1K", "FLASH=2K"], []),
    (["FLASH=101%"], []), ([], ["RAM=10%"]), ([], ["STACK=1K"]), ([], ["RAM="])])
def test_bad_arguments(project_root, limits, reserves):
    with pytest.raises(AvtError) as err:
        check(project_root, MAP, limits, reserves)
    assert err.value.code == "ARGS_INVALID"


def test_program_memory_at_zero(project_root):
    """nRF51, SAMD e AVR: la memoria di programma comincia a 0, dove stanno anche le sezioni di debug."""
    text = (MAP.replace("0x0000000008000000 0x0000000000010000", "0x0000000000000000 0x0000000000010000")
            .replace("0x000000000800", "0x000000000000"))
    result = check(project_root, text, reserves=["RAM=1"])
    assert result[0] == "pass" and used(result) == {"RAM": 0x1018, "FLASH": 0x8f14}


def test_only_code_at_zero(project_root):
    text = HEAD.replace("0x0000000008000000", "0x0000000000000000") + "\n.text  0x00000000 0x100\n" + TAIL
    assert used(check(project_root, text)) == {"RAM": 0, "FLASH": 0x100}


def test_initialised_piece_makes_bss_count_in_flash(project_root):
    text = MAP.replace(" COMMON         0x000000002000098c       0x8c", " .mydata        0x000000002000098c       0x8c")
    result = check(project_root, text)
    assert used(result)["FLASH"] == 0x8f14 + 0x9a8 and "LOAD_UNCERTAIN" in codes(result)
    text = MAP.replace(" *(.bss)\n", " *(.bss)\n                0x0000000020000070        0x4 LONG 0x12345678\n")
    assert used(check(project_root, text))["FLASH"] == 0x8f14 + 0x9a8


DEBUG = """
.comment        0x0000000000000000       0x40
 .comment       0x0000000000000000       0x40 build/main.o

.debug_info     0x0000000000000000   0x180000
 .debug_info    0x0000000000000000   0x180000 build/main.o

.ARM.attributes
                0x0000000000000000       0x34
"""
LAST = """
.last_section   0x0000000008008f14        0x4
 .last_section  0x0000000008008f14        0x4 zephyr/libzephyr.a(last_section_id.c.obj)
OUTPUT(zephyr/zephyr.elf elf32-littlearm)
"""


@pytest.mark.parametrize("flash", ["0800", "0000"])
def test_debug_sections_before_the_last_one(project_root, flash):
    """Zephyr su ARM mette `.last_section` dopo le sezioni di debug."""
    text = (HEAD + FLASH_SECTIONS + DATA + BSS + DEBUG + LAST).replace("0x000000000800", f"0x00000000{flash}")
    result = check(project_root, text, reserves=["RAM=1"])
    assert (result[0], codes(result), used(result)) == ("pass", [], {"RAM": 0xa18, "FLASH": 0x8f18})
    assert result[2]["not_loaded"] == [".comment", ".debug_info", ".ARM.attributes"]


ITCM = "ITCMRAM          0x0000000000000000 0x0000000000010000 xrw\n*default*"


@pytest.mark.parametrize("name", [".itcm_stack", ".debugger", ".attributes_table", ".commento", ".stack"])
def test_unknown_section_at_zero_in_a_region(project_root, name):
    """`(NOLOAD)` in ITCMRAM: niente «load address», e l'indirizzo è quello delle sezioni di debug."""
    text = MAP.replace("*default*", ITCM).replace("\n.ARM.attributes\n", f"\n{name}  0x0 0x14000\n {name} 0x0 0x14000 a.o\n"
                                                                         "\n.ARM.attributes\n", 1)
    result = check(project_root, text, reserves=["RAM=1"])
    assert (result[0], codes(result), result[1][0].where) == ("not_run", ["SECTION_NOT_PLACED"], name)
    assert name not in result[2]["not_loaded"]


@pytest.mark.parametrize("name", [".debug_line", ".debug", ".comment", ".stab", ".stabstr", ".riscv.attributes",
                                  ".note.gnu.avr.deviceinfo", ".xt.prop", ".xt.lit._ZN3foo", ".xtensa.info",
                                  ".GCC.command.line"])
def test_known_unloaded_sections_at_zero(project_root, name):
    text = MAP.replace("*default*", ITCM).replace("\n.ARM.attributes\n", f"\n{name}  0x0 0x14000\n\n.ARM.attributes\n", 1)
    result = check(project_root, text, reserves=["RAM=1"])
    assert (result[0], codes(result)) == ("pass", []) and used(result)["ITCMRAM"] == 0


def test_unknown_section_at_zero_without_a_region(project_root):
    """ITCMRAM usata ma non dichiarata in MEMORY: 80 KiB non si perdono in silenzio."""
    text = MAP.replace("\n.ARM.attributes\n", "\n.itcm_stack  0x0 0x14000\n .itcm_stack 0x0 0x14000 a.o\n\n.ARM.attributes\n", 1)
    result = check(project_root, text, reserves=["RAM=1"])
    assert (result[0], codes(result), result[1][0].where) == ("not_run", ["SECTION_NOT_PLACED"], ".itcm_stack")
    assert "81920" in result[1][0].message and ".itcm_stack" not in result[2]["not_loaded"]


def test_code_copied_to_address_zero(project_root):
    itcm = "\n.itcm  0x0 0x100 load address 0x0000000008008f14\n .text.fast 0x0 0x100 a.o\n"
    result = check(project_root, HEAD.replace("*default*", ITCM) + FLASH_SECTIONS + DATA + itcm + TAIL, reserves=["RAM=1"])
    assert result[0] == "pass" and used(result) == {"RAM": 0x70, "ITCMRAM": 0x100, "FLASH": 0x9014}


NOLOAD = """
.lwip_sec       0x0000000030000000     0x4b00 load address 0x0000000008008f14
 .RxDescripSection
                0x0000000030000000       0x60 ./LWIP/Target/ethernetif.o
 *fill*         0x0000000030000060       0x20\x20
 .Rx_PoolSection
                0x0000000030000100     0x4a00 ./LWIP/Target/ethernetif.o
"""


def test_buffer_that_may_not_be_loaded(project_root):
    """Esempio ST per H743 con LwIP: `(NOLOAD)` e `AT> FLASH`. La mappa non dice se i byte vanno in flash."""
    head = HEAD.replace("*default*", "RAM_D2           0x0000000030000000 0x0000000000048000 xrw\n*default*")
    text = head + FLASH_SECTIONS + DATA + NOLOAD + TAIL
    result = check(project_root, text, reserves=["RAM=1"])
    assert (result[0], codes(result), result[1][0].where) == ("pass", ["LOAD_UNCERTAIN"], "FLASH")
    assert ".lwip_sec 19200" in result[1][0].message and used(result)["FLASH"] == 0x8f14 + 0x4b00
    result = check(project_root, text, ["FLASH=40K"], ["RAM=1"])  # oltre solo se si carica
    assert (result[0], codes(result)) == ("not_run", ["BUDGET_UNCERTAIN"])
    assert ".lwip_sec 19200" in result[1][0].message and result[1][0].severity == "warning"
    assert "MEMORY_OVER_BUDGET" in result[1][0].message
    result = check(project_root, text, ["FLASH=30K"], ["RAM=1"])  # oltre in ogni caso
    assert result[0] == "fail" and "MEMORY_OVER_BUDGET" in codes(result) and "BUDGET_UNCERTAIN" not in codes(result)
    result = check(project_root, text, ["RAM_D2=16K"], ["RAM=1"])  # in RAM i byte sono certi
    assert result[0] == "fail" and [d.where for d in result[1] if d.severity == "error"] == ["RAM_D2"]


def test_known_data_piece_makes_the_load_certain(project_root):
    text = HEAD + FLASH_SECTIONS + DATA.replace("0x70", "0x74") + " .mydata  0x0000000020000070 0x4 a.o\n" + TAIL
    assert codes(check(project_root, text, reserves=["RAM=1"])) == []


TWIN = ("DROM             0x000000003c000020 0x0000000001ffffe0 r\n"
        "PSRAM            0x000000003c000020 0x0000000001ffffe0 xrw\n*default*")
CONST = "\n.flash.rodata   0x000000003c000020     0x9000\n .rodata.a 0x3c000020 0x9000 a.o\n"


def test_twin_regions_are_one(project_root):
    """ESP32-S3: la flash e la PSRAM si vedono nella stessa finestra di indirizzi."""
    text = HEAD.replace("*default*", TWIN) + FLASH_SECTIONS + CONST + DATA + TAIL
    result = check(project_root, text, reserves=["RAM=1"])
    assert (result[0], codes(result)) == ("pass", [])
    assert used(result) == {"RAM": 0x70, "FLASH": 0x8f14, "DROM": 0x9000} and result[2]["regions"][2]["aliases"] == ["PSRAM"]
    assert check(project_root, text, ["PSRAM=32K"], ["RAM=1"])[0] == "fail"
    assert check(project_root, text, [], ["RAM=1", "PSRAM=32M"])[0] == "fail"
    with pytest.raises(AvtError) as err:
        check(project_root, text, ["PSRAM=32K", "DROM=1M"])
    assert err.value.code == "ARGS_INVALID"


def test_section_that_runs_into_an_overlapping_region(project_root):
    text = MAP.replace("*default*", "BOOT             0x0000000008001000 0x0000000000001000 xr\n*default*")
    result = check(project_root, text, reserves=["RAM=1"])
    assert result[0] == "not_run" and "SECTION_NOT_PLACED" in codes(result)


def test_hole_before_a_fixed_section_counts(project_root):
    fixed = "\n.config         0x000000000800fc00      0x100\n .config        0x000000000800fc00      0x100 build/c.o\n"
    result = check(project_root, HEAD + FLASH_SECTIONS + fixed + DATA + TAIL, ["FLASH=90%"], ["RAM=1"])
    assert (result[0], codes(result)) == ("fail", ["MEMORY_OVER_BUDGET"])
    assert "vuoti" in result[1][0].message and used(result)["FLASH"] == 0xfd00


@pytest.mark.parametrize("cut", ["\n.bss  ", "\n._user_heap_stack", "OUTPUT(", ".data           0x"])
def test_truncated_map_never_passes(project_root, cut):
    result = check(project_root, MAP[:MAP.index(cut) + 1], reserves=["RAM=1"])
    assert result[0] == "not_run" and "MAP_INCOMPLETE" in codes(result)


def test_cut_in_the_last_line(project_root):
    result = check(project_root, MAP[:-10], reserves=["RAM=1"])
    assert (result[0], codes(result)) == ("not_run", ["MAP_INCOMPLETE"])


def test_truncated_but_already_over(project_root):
    result = check(project_root, MAP[:MAP.index("\n.bss  ") + 1], ["FLASH=1K"], ["RAM=1"])
    assert result[0] == "fail" and set(codes(result)) == {"MEMORY_OVER_BUDGET", "MAP_INCOMPLETE"}


def test_section_outside_every_region(project_root):
    extra = "\n.ccmram         0x0000000010000000      0x200\n .ccmram        0x0000000010000000      0x200 build/m.o\n"
    result = check(project_root, HEAD + FLASH_SECTIONS + extra + DATA + TAIL, reserves=["RAM=1"])
    assert (result[0], codes(result)) == ("not_run", ["SECTION_NOT_PLACED"])
    assert result[1][0].where == ".ccmram"


def test_code_at_zero_without_a_region(project_root):
    """Una sezione a 0 che viene prima delle altre non è di debug: la regione manca nello script."""
    text = HEAD + "\n.text           0x0000000000000000     0x8000\n .text 0x0 0x8000 a.o\n" + DATA + TAIL
    result = check(project_root, text, reserves=["RAM=1"])
    assert result[0] == "not_run" and "SECTION_NOT_PLACED" in codes(result)


def test_section_in_two_regions(project_root):
    """Una regione contenuta in un'altra: si sovrappongono in parte."""
    text = MAP.replace("*default*", "BOOT             0x0000000008000000 0x0000000000001000 xr\n*default*")
    result = check(project_root, text, reserves=["RAM=1"])
    assert result[0] == "not_run" and "SECTION_NOT_PLACED" in codes(result)


def test_section_past_the_end(project_root):
    text = MAP.replace("0x0000000000005000 xrw", "0x0000000000001000 xrw")
    result = check(project_root, text, reserves=["RAM=1"])
    assert (result[0], codes(result)) == ("fail", ["MEMORY_OVER_BUDGET"])


def test_no_memory_command(project_root):
    text = "\n".join(line for line in MAP.split("\n") if not line.startswith(("RAM  ", "FLASH  ")))
    result = check(project_root, text)
    assert result[0] == "not_run" and "REGION_UNBOUNDED" in codes(result)


def test_region_without_a_real_limit(project_root):
    text = MAP.replace("0x0000000000005000 xrw", "0x00000000ffffffff xrw")
    result = check(project_root, text, reserves=["RAM=1"])
    assert (result[0], codes(result)) == ("not_run", ["REGION_UNBOUNDED"])
    assert check(project_root, text, ["RAM=20K"], ["RAM=1"])[0] == "pass"
    assert check(project_root, text, ["RAM=50%"], ["RAM=1"])[0] == "not_run"


@pytest.mark.parametrize("text", [
    "", "x", "             VMA              LMA     Size Align Out     In      Symbol\n",
    "Component: ARM Compiler 6.19\n\nMemory Map of the image\n", "Memory Configuration\n",
    "Configurazione della memoria\n\nNome  Origine  Lunghezza  Attributi\n"])
def test_other_linkers(project_root, text):
    result = check(project_root, text)
    assert (result[0], codes(result)) == ("not_run", ["FORMAT_UNSUPPORTED"])


@pytest.mark.parametrize("line", [".x 0x20000000 zero", ".x 0x20000000 0x10 load address", ".x 0x20000000 0x10 AT 0x3",
                                  ".x 0x20000000", ".un_nome_molto_lungo\n                0x20000000 0x10 altro 0x3"])
def test_unknown_section_line(project_root, line):
    result = check(project_root, HEAD + f"\n{line}\n" + FLASH_SECTIONS + TAIL, reserves=["RAM=1"])
    assert result[0] == "not_run" and "MAP_INCOMPLETE" in codes(result)


def test_unknown_region_line(project_root):
    text = MAP.replace("RAM              0x0000000020000000 0x0000000000005000", "RAM              0x0000000020000000 ????")
    result = check(project_root, text)
    assert result[0] == "not_run" and "MAP_INCOMPLETE" in codes(result)


def test_no_sections(project_root):
    result = check(project_root, HEAD + "OUTPUT(a.elf elf32-littlearm)\n", reserves=["RAM=1"])
    assert (result[0], codes(result)) == ("not_run", ["MAP_INCOMPLETE"])


def test_windows_newlines_and_short_addresses(project_root):
    text = MAP.replace("0x00000000", "0x")
    (project_root / "app.map").write_bytes(text.replace("\n", "\r\n").encode())
    result = membudget.check(project_root, "app.map", [], ["RAM=1"])
    assert result[0] == "pass" and used(result) == {"RAM": 0x1018, "FLASH": 0x8f14}


def test_hostile_text(project_root):
    start = time.process_time()
    assert check(project_root, HEAD + "\n." + "a " * 2_000_000 + "\n" + TAIL)[0] == "not_run"
    many = "".join(f"\n.s{i} 0x08000000 0x10\n" for i in range(60_000))
    result = check(project_root, HEAD + many + TAIL)
    assert result[0] == "not_run" and "MAP_INCOMPLETE" in codes(result)
    assert check(project_root, HEAD + " .bss" + " " * 500_000 + "x\n" + FLASH_SECTIONS + TAIL)[0] != "error"
    assert time.process_time() - start < 10


def test_big_real_size_map_is_read(project_root):
    """Le mappe di ESP-IDF e Zephyr superano i 5 MiB degli altri ingressi."""
    pieces = " .text.f        0x0000000008000640        0x4 build/main.o\n" * 120_000
    text = MAP.replace(" .text.main ", pieces + " .text.main ")
    assert len(text) > 6 * 1024 * 1024
    assert check(project_root, text, reserves=["RAM=1"])[0] == "pass"


def test_too_large(project_root, monkeypatch):
    monkeypatch.setattr(membudget, "MAX_MAP_BYTES", 1000)
    with pytest.raises(AvtError) as err:
        check(project_root, MAP)
    assert (err.value.code, err.value.status) == ("INPUT_TOO_LARGE", "fail")


def test_paths(project_root, tmp_path):
    (tmp_path / "fuori.map").write_text(MAP, encoding="utf-8")
    for arg, code in (("manca.map", "INPUT_NOT_FOUND"), ("../fuori.map", "INPUT_OUTSIDE_ROOT"), (".", "INPUT_NOT_FOUND")):
        with pytest.raises(AvtError) as err:
            membudget.check(project_root, arg, [], [])
        assert err.value.code == code
    try:
        os.symlink(tmp_path / "fuori.map", project_root / "link.map")
    except OSError:
        pytest.skip("collegamenti non permessi")
    with pytest.raises(AvtError) as err:
        membudget.check(project_root, "link.map", [], [])
    assert err.value.code == "INPUT_UNREADABLE"


def test_names_are_data(project_root):
    long = "." + "n" * 5000
    text = HEAD + f"\n{long} 0x10000000 0x10\n" + FLASH_SECTIONS + TAIL
    result = check(project_root, text, reserves=["RAM=1"])
    assert len(str(result)) < 5000


def test_script(project_root, run_script):
    (project_root / "app.map").write_text(MAP, encoding="utf-8")
    code, out = run_script(SCRIPT, "--map", "app.map", "--reserve", "RAM=1K", "--limit", "FLASH=90%")
    assert (code, out["status"]) == (0, "pass") and out["regions"][1]["percent"] == 62.1
    code, out = run_script(SCRIPT, "--map", "app.map", "--limit", "FLASH=1K", "--limit", "RAM=1K")
    assert code == 1 and [d["code"] for d in out["details"]].count("MEMORY_OVER_BUDGET") == 2
    code, out = run_script(SCRIPT)
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
