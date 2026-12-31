// What step 7 can compile: classes, fields, and methods whose bodies are empty.
interface Drawable {
  void draw();
}

abstract class Base {
  static int count;
  int id;
  abstract void reset();
  void touch(int n) { }
}

class Point extends Base implements Drawable {
  int x, y;
  volatile boolean seen;
  String name;
  int[] history;
  Point next;
  Point() { }
  public void draw() { }
  void reset() { }
  synchronized void moveTo(int nx, int ny, long when) { }
  public static void main(String[] args) { }
}
