import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # numpy yüklenmeden önce: yoksa hiç kullanılmayan iş parçacıkları için 740 MB ayırıyor
__version__ = "0.1.2"
