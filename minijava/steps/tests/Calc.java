class Calc {
  int base;
  int add(int x) { return base + x; }
  public static void main(String[] args) {
    Calc c = new Calc();
    c.base = 40;
    System.out.println(c.add(2));
  }
}
