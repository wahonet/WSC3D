"""Start and stop JSON-line workers owned by this service, including their Windows children."""
import json
import os
import queue
import subprocess
import threading


def start_worker(command, log_path, timeout):
    """Start a worker and read its boot line; returns (process, lines, boot).

    The worker must answer {"ok": true, ...} first. Any failure stops the process,
    so a half-started worker never keeps GPU memory. The log handle is only held
    by the child; the service does not leak one per restart.
    """
    with open(log_path, 'a', encoding='utf-8') as log:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                   text=True, encoding='utf-8', bufsize=1,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    try:
        lines = line_reader(process)
        try:
            line = lines.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError(f'启动超过 {timeout} 秒无响应，已停止') from None
        if not line.strip():
            raise RuntimeError(f'工作进程启动后立即退出（exit={process.poll()}）')
        boot = json.loads(line)
        if not boot.get('ok'):
            raise RuntimeError(boot.get('error') or '工作进程报告启动失败')
        return process, lines, boot
    except BaseException:
        stop_worker(process)
        raise


def stop_worker(process):
    try:
        if process.poll() is not None:
            return
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=15)
        else:
            process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
    finally:
        # Release the pipe handles too; each restart would otherwise leak two.
        for stream in (process.stdin, process.stdout):
            if stream is not None:
                try:
                    stream.close()
                except (OSError, ValueError):
                    pass


def line_reader(process):
    """Queue the worker's stdout lines so replies can be awaited with a timeout; '' marks EOF."""
    lines = queue.Queue()

    def pump():
        try:
            for line in iter(process.stdout.readline, ''):
                lines.put(line)
        except (OSError, ValueError):
            pass
        lines.put('')

    threading.Thread(target=pump, name=f'worker-{process.pid}-stdout', daemon=True).start()
    return lines
