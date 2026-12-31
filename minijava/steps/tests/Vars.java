// What step 9 adds: local variables, parameters, fields, assignment, method calls.
class Vars {
  static int total = 10;
  static String label = "total";
  int base = 3;                  // stored by the constructor, which nobody calls before step 11

  static int square(int x) { return x * x; }
  static int sumOfSquares(int a, int b) {
    int s = square(a);
    s = s + square(b);
    return s;
  }
  static void add(int n) { total = total + n; }
  int scaled(int k) { return base * k; }
  int twice() { return scaled(2); }

  public static void main(String[] args) {
    int a = 3;
    int b = 4;
    int c = sumOfSquares(a, b);
    System.out.println(c);
    a = a + 1;
    b++;
    System.out.println(a * b);
    add(c);
    Vars.add(7);
    System.out.println(label);
    System.out.println(total);
    boolean ok = true;
    System.out.println(ok);
    String s = "abc";
    System.out.println(s.length());
    long big = 5;
    System.out.println(big);
    {
      int inner = 99;
      System.out.println(inner);
    }
    int reused = 7;
    System.out.println(reused);
  }
}
