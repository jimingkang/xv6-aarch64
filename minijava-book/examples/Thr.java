class Worker extends Thread {
  int id;
  Worker(int id) { this.id = id; }
  public void run() {
    if (id == 2) throw new RuntimeException("worker 2 failed");
    System.out.println("worker " + id + " done");
  }
}
class Sleeper extends Thread {
  public void run() {
    try {
      Thread.sleep(10000);
      System.out.println("woke up");
    } catch (InterruptedException e) {
      System.out.println("interrupted: " + e.getMessage());
    }
  }
}
class Thr {
  public static void main(String[] args) throws InterruptedException {
    Worker a = new Worker(1);
    Worker b = new Worker(2);
    a.start();
    a.join();
    b.start();
    b.join();
    if (!b.isAlive()) System.out.println("worker 2 is gone, main goes on");
    Sleeper s = new Sleeper();
    s.start();
    Thread.sleep(50);
    s.interrupt();
    s.join();
    System.out.println("main done");
  }
}
