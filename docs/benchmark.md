# Время проверок

Для сравнения взято Total duration в GitHub Actions. Код и тесты одинаковые. В обоих PR deploy не запускается.

| Вариант | Попытка 1, с | Попытка 2, с | Попытка 3, с | Среднее, с |
|---|---:|---:|---:|---:|
| Последовательно, без кэша | [95](https://github.com/glebtyryshkin/dsa-rgz-27-final/actions/runs/50600290436/attempts/1) | [115](https://github.com/glebtyryshkin/dsa-rgz-27-final/actions/runs/50600290436/attempts/2) | [106](https://github.com/glebtyryshkin/dsa-rgz-27-final/actions/runs/50600290436/attempts/3) | 105,33 |
| Параллельно, с кэшем pip | [35](https://github.com/glebtyryshkin/dsa-rgz-27-final/actions/runs/50600361038/attempts/1) | [42](https://github.com/glebtyryshkin/dsa-rgz-27-final/actions/runs/50600361038/attempts/2) | [56](https://github.com/glebtyryshkin/dsa-rgz-27-final/actions/runs/50600361038/attempts/3) | 44,33 |

В параллельном варианте использовался кэш, сохранённый в main. Среднее время сократилось на 61 с (57,91 %). Эффекты кэша и параллельного запуска отдельно не измерялись.
