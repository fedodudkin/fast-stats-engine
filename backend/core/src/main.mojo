from std.python import Python, PythonObject
from std.collections.string import atof
from stats import mean, stddev


def parse_csv_values(read path: String) raises -> List[Float64]:
    var py_csv = Python.import_module("csv")
    var py_open = Python.import_module("builtins").open
    var py_file: PythonObject
    try:
        py_file = py_open(path, "r", newline="")
    except:
        raise Error("Не удалось открыть CSV-файл (возможно, файл заблокирован или удален)")
    var reader = py_csv.reader(py_file)

    var values = List[Float64]()

    for row in reader:
        if len(row) == 0:
            continue

        var raw = String(py=row[0]).strip()
        if len(raw) == 0:
            continue

        try:
            values.append(atof(raw))
        except:
            continue

    py_file.close()
    # Возвращаем через transfer sigil (^), чтобы передать владение
    # без копирования всего списка
    return values^


def run_analysis() raises -> Int:
    var py_sys = Python.import_module("sys")
    var py_stderr = py_sys.stderr

    var py_os = Python.import_module("os")
    var csv_path = String(py=py_os.getenv("CSV_PATH", ""))

    if len(csv_path) == 0:
        _ = py_stderr.write("Error: переменная окружения CSV_PATH не задана или пуста\n")
        return 2

    try:
        var values = parse_csv_values(csv_path)
        var count = len(values)

        if count == 0:
            print(t'{{"count": 0, "mean": 0.0, "stddev": 0.0}}')
            return 0

        # Передача по ссылке — нет копирования List
        var avg = mean(values)
        var sigma = stddev(values, avg)
        var py_math = Python.import_module("math")
        if not py_math.isfinite(avg) or not py_math.isfinite(sigma):
            _ = py_stderr.write("Переполнение при вычислении статистики.\n")
            return 4

        print(t'{{"count": {count}, "mean": {avg}, "stddev": {sigma}}}')
        return 0
    except e:
        _ = py_stderr.write("Не удалось проанализировать CSV: " + String(e) + "\n")
        return 1


def main() raises:
    var exit_code = run_analysis()
    if exit_code != 0:
        var py_sys = Python.import_module("sys")
        py_sys.exit(exit_code)
    return