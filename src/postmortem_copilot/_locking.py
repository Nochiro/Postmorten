"""Process lifetime, nonblocking exclusive leases. Closing the file releases it."""
import errno
import os


def exclusive(file):
    if os.name == 'nt':
        import msvcrt
        # Locking beyond EOF is permitted; do not write into the lease file.
        file.seek(0)
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            if error.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise BlockingIOError(error.errno, 'storage already has a writer') from error
            raise
    else:
        import fcntl
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
