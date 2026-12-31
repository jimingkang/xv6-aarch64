// What step 8 can compile: constants, + - * / %, print and return.
class Seven {
  static int answer() { return 6 * 7; }        // nobody can call it before step 9
  public static void main(String[] args) {
    System.out.println(1 + 2 * 3);
    System.out.println((1 + 2) * 3);
    System.out.println(100 - 7 * (2 + 3) % 4);
    System.out.println(-5 / 2);
    System.out.println(1000 * 1000);
    System.out.println(70000 + 1);
    System.out.print("hello, ");
    System.out.println("class file");
    System.out.println(true);
    System.out.println();
  }
}
