// wait(ms), join(ms), interrupt() and InterruptedException

class Sleeper extends Thread {
    volatile String result = "none";
    public void run() {
        try {
            Thread.sleep(60000);
            result = "slept";
        } catch (InterruptedException e) {
            result = "interrupted in sleep, flag=" + isInterrupted();
        }
    }
}

class Waiter extends Thread {
    Object lock;
    volatile boolean holding;
    volatile String result = "none";
    Waiter(Object lock) { this.lock = lock; }
    public void run() {
        synchronized (lock) {
            holding = true;
            try {
                lock.wait();
                result = "notified";
            } catch (InterruptedException e) {
                lock.notifyAll();             // legal only if the lock is held again
                result = "interrupted in wait, still owner";
            }
        }
    }
}

class Spinner extends Thread {
    volatile int rounds;
    public void run() {
        while (!Thread.currentThread().isInterrupted()) rounds++;
    }
}

class Joiner extends Thread {
    Thread other;
    volatile String result = "none";
    Joiner(Thread other) { this.other = other; }
    public void run() {
        try {
            other.join();
            result = "joined";
        } catch (InterruptedException e) {
            result = "interrupted in join";
        }
    }
}

// class initialisation waits for another thread; an interrupt must survive it
class Slow {
    static volatile boolean started;
    static int value = make();
    static int make() {
        started = true;
        try { Thread.sleep(80); } catch (InterruptedException e) { return -1; }
        return 5;
    }
}

class First extends Thread {
    public void run() { int v = Slow.value; }
}

class Second extends Thread {
    volatile String result = "none";
    public void run() {
        while (!Gate.open) Thread.yield();
        Thread.currentThread().interrupt();
        int v = Slow.value;                   // blocks until First has finished
        result = "value=" + v + " flag=" + Thread.interrupted();
    }
}

class Gate {
    static volatile boolean open;
}

public class Interrupts {
    public static void main(String[] args) throws InterruptedException {
        Object o = new Object();
        synchronized (o) {
            o.wait(30);                       // nobody notifies: must time out
        }
        System.out.println("1. timed wait returned");

        Sleeper s = new Sleeper();
        s.start();
        s.join(30);
        System.out.println("2. join(30) returned, alive=" + s.isAlive());
        s.interrupt();
        s.join();
        System.out.println("3. " + s.result);

        Object lock = new Object();
        Waiter w = new Waiter(lock);
        w.start();
        while (!w.holding) Thread.yield();
        synchronized (lock) {                 // w is now in the wait set
            w.interrupt();                    // w must wait for us to unlock
            System.out.println("4. while we hold the lock: " + w.result);
        }
        w.join();
        System.out.println("5. " + w.result);

        Thread.currentThread().interrupt();
        try {
            Thread.sleep(60000);
        } catch (InterruptedException e) {
            System.out.println("6. pending interrupt: " + e.getMessage());
        }
        Thread.currentThread().interrupt();
        boolean first = Thread.interrupted();
        boolean second = Thread.interrupted();
        System.out.println("7. interrupted() " + first + " then " + second);

        Spinner p = new Spinner();
        p.start();
        Thread.sleep(20);
        p.interrupt();
        p.join();
        System.out.println("8. spinner stopped, flag seen");

        Sleeper s2 = new Sleeper();
        s2.start();
        Joiner j = new Joiner(s2);
        j.start();
        j.interrupt();
        j.join();
        synchronized (s2) {                   // join must not leak s2's monitor
            s2.notifyAll();
        }
        System.out.println("9. " + j.result);
        s2.interrupt();
        s2.join(60000);
        System.out.println("10. timed join, alive=" + s2.isAlive());

        try {
            synchronized (o) { o.wait(-1); }
        } catch (IllegalArgumentException e) {
            System.out.println("11. negative timeout rejected");
        }

        First one = new First();
        Second two = new Second();
        two.start();
        one.start();
        Thread.sleep(20);                     // One is now inside Slow's initialiser
        Gate.open = true;
        one.join();
        two.join();
        System.out.println("12. " + two.result);
    }
}
