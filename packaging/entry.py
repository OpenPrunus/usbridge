import multiprocessing
from usbridge.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
