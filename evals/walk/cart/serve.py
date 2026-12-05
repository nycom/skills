import socket

from cart import Cart


def handle(line):
    sku, qty, price = line.split(",")
    cart = Cart()
    cart.add(sku, int(qty), float(price))
    return cart.total()


if __name__ == "__main__":
    with socket.create_server(("127.0.0.1", 0)) as srv:
        print("listening on", srv.getsockname()[1], flush=True)
        conn, _ = srv.accept()
        with conn:
            conn.sendall(str(handle(conn.recv(256).decode())).encode())
