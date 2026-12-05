// interfaces, abstract classes and invokeinterface

interface Figure {
    int SIDES_UNKNOWN = -1;
    int area();
    String name();
}

interface Solid extends Figure {
    int volume(int height);
}

abstract class Base implements Figure {
    static int made;
    Base() { made++; }
    public String describe() { return name() + " area=" + area(); }
}

class Tile extends Base {
    int s;
    Tile(int s) { this.s = s; }
    public int area() { return s * s; }
    public String name() { return "tile"; }
}

class Prism extends Base implements Solid {
    public int area() { return 6; }
    public String name() { return "prism"; }
    public int volume(int h) { return area() * h; }
}

class Job implements Runnable {
    volatile int result;
    public void run() { result = 42; }
}

public class Figures {
    static String show(Figure s) { return s.name() + "/" + s.area(); }

    public static void main(String[] args) throws InterruptedException {
        Figure[] all = new Figure[2];
        all[0] = new Tile(3);
        all[1] = new Prism();
        int total = 0;
        for (int i = 0; i < all.length; i++) {
            System.out.println(show(all[i]));
            total += all[i].area();
        }
        System.out.println("total=" + total + " made=" + Base.made);
        Base b = new Tile(4);
        System.out.println(b.describe());
        System.out.println(b.area());
        Solid p = new Prism();
        System.out.println(show(p) + " volume=" + p.volume(5));
        System.out.println(p.area() + " " + p.name() + " " + p.SIDES_UNKNOWN);
        System.out.println("constant " + Figure.SIDES_UNKNOWN);
        Job j = new Job();
        Runnable r = j;
        Thread t = new Thread(r);
        t.start();
        t.join();
        System.out.println("job " + j.result);
        j.result = 0;
        r.run();                              // a direct call through the interface
        System.out.println("direct " + j.result);
    }
}
