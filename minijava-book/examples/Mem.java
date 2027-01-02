class Point {
  int x;
  int y;
}
class Mem {
  static int count = 7;
  public static void main(String[] args) {
    Point p = new Point();
    p.x = 1;
    p.y = 2;
    int[] a = new int[5];
    Point q = new Point();
    String s = "hi";
    System.out.println(p.x + p.y + a.length + count + s.length());
  }
}
