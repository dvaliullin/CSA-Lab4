from __future__ import annotations

from pathlib import Path

from tests.test_golden import GOLDEN_DIR, dump_golden_yaml, run_pipeline

EXAMPLES_DIR = Path("examples")


def read_asm(name: str) -> str:
    return (EXAMPLES_DIR / name).read_text(encoding="utf-8")


def with_lib(main_name: str, stdin: str) -> dict[str, object]:
    return {
        "in_source_lib": read_asm("lib_io.asm"),
        "in_source": read_asm(main_name),
        "in_stdin": stdin,
    }


TESTS: dict[str, dict[str, object]] = {
    "cat.yml": {
        "in_source": read_asm("cat.asm"),
        "in_stdin": "foo\n",
    },
    "hello.yml": with_lib("hello.asm", ""),
    "hello_user_name.yml": with_lib("hello_user_name.asm", "Alice\n"),
    "sort.yml": with_lib("sort.asm", "6 25 10 99 3 42 17"),
    "double_prec.yml": with_lib("double_prec.asm", ""),
    "collatz_length.yml": with_lib("collatz_length.asm", "13"),
    "infix_to_rpn.yml": with_lib("infix_to_rpn.asm", "10 - 2 - 3"),
    "pairwise_add_sub.yml": with_lib("pairwise_add_sub.asm", "3 -5 2 100 -40 7 7"),
    "pairwise_add_sub_scalar.yml": with_lib("pairwise_add_sub_scalar.asm", "3 -5 2 100 -40 7 7"),
}


def update_all() -> None:
    GOLDEN_DIR.mkdir(exist_ok=True)
    for fname, test_info in TESTS.items():
        print(f"Generating golden: {fname} ...")
        golden_data: dict[str, object] = dict(test_info)
        res = run_pipeline(golden_data)
        golden_data.update(res)
        dump_golden_yaml(golden_data, GOLDEN_DIR / fname)
    print("All 9 golden tests updated successfully!")


if __name__ == "__main__":
    update_all()
