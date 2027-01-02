class Exc {
  static int div(int a, int b) {
    try {
      return a / b;
    } catch (ArithmeticException e) {
      return -1;
    } finally {
      System.out.println("done");
    }
  }
  static void deep(int n) {
    if (n == 0) throw new IllegalStateException("bottom");
    deep(n - 1);
  }
  public static void main(String[] args) {
    System.out.println(div(6, 3));
    System.out.println(div(1, 0));
    try {
      deep(2);
    } catch (RuntimeException e) {
      System.out.println("caught " + e.getMessage());
    }
    deep(1);
    System.out.println("not reached");
  }
}
