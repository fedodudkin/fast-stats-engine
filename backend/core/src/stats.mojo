from std.math import sqrt

comptime LANES = 8


def mean(read values: List[Float64]) -> Float64:
    var size = len(values)
    if size == 0:
        return 0.0

    var vector_sum = SIMD[DType.float64, LANES](0.0)
    var i: Int = 0

    # Векторизованное суммирование по 8 элементов за итерацию
    while i + LANES <= size:
        var chunk = SIMD[DType.float64, LANES](
            values[i],
            values[i + 1],
            values[i + 2],
            values[i + 3],
            values[i + 4],
            values[i + 5],
            values[i + 6],
            values[i + 7],
        )
        vector_sum += chunk
        i += LANES

    # Горизонтальная свертка SIMD-регистра
    var total: Float64 = 0.0
    var lane: Int = 0
    while lane < LANES:
        total += vector_sum[lane]
        lane += 1

    # Хвост массива — скалярная обработка остатка
    while i < size:
        total += values[i]
        i += 1

    return total / Float64(size)


def stddev(read values: List[Float64], avg: Float64) -> Float64:
    var size = len(values)
    if size <= 1:
        return 0.0

    var vector_var_sum = SIMD[DType.float64, LANES](0.0)
    var i: Int = 0

    # Векторизованное суммирование квадратов отклонений
    while i + LANES <= size:
        var chunk = SIMD[DType.float64, LANES](
            values[i],
            values[i + 1],
            values[i + 2],
            values[i + 3],
            values[i + 4],
            values[i + 5],
            values[i + 6],
            values[i + 7],
        )
        var delta = chunk - SIMD[DType.float64, LANES](avg)
        vector_var_sum += delta * delta
        i += LANES

    # Свертка вариации
    var variance_sum: Float64 = 0.0
    var lane: Int = 0
    while lane < LANES:
        variance_sum += vector_var_sum[lane]
        lane += 1

    # Обработка хвоста
    while i < size:
        var delta = values[i] - avg
        variance_sum += delta * delta
        i += 1

    # Сохраняем оригинальную логику: генеральная дисперсия (делим на N)
    var variance = variance_sum / Float64(size)
    return sqrt(variance)