// What step 11 adds: new, this, obj.field, arrays, string +, super(...), throw.
interface Named { String name(); }

abstract class Shape implements Named {
  static int made;
  int id;
  Shape() { made = made + 1; id = made; }
  abstract int area();
  public String toString() { return name() + "#" + id + " area=" + area(); }
}

class Rect extends Shape {
  int w, h;
  Rect(int w, int h) { this.w = w; this.h = h; }
  int area() { return w * h; }
  public String name() { return "rect"; }
}

class Square extends Rect {
  Square(int s) { super(s, s); }
  public String name() { return "square"; }
}

class Stack {
  int[] items = new int[8];
  int n;
  void push(int v) {
    if (n == items.length) throw new RuntimeException("stack is full");
    items[n] = v;
    n++;
  }
  int pop() { n--; return items[n]; }
}

public class Shapes {
  public static void main(String[] args) {
    Shape[] all = new Shape[3];
    all[0] = new Rect(3, 4);
    all[1] = new Square(5);
    all[2] = new Rect(1, 10);
    int total = 0;
    for (int i = 0; i < all.length; i++) {
      System.out.println(all[i]);
      total += all[i].area();
    }
    System.out.println("total area " + total + ", made " + Shape.made);
    Stack s = new Stack();
    for (int i = 1; i <= 5; i++) s.push(i * i);
    s.items[0] += 100;
    String line = "";
    while (s.n > 0) line += s.pop() + " ";
    System.out.println(line);
    Named who = all[1];
    System.out.println(who.name().length());
  }
}
