#ifndef XV6_KERNEL_RBTREE_H
#define XV6_KERNEL_RBTREE_H

// Intrusive red-black tree in the style of Linux <linux/rbtree.h>.
//
// The tree does no allocation and knows nothing about keys: a user embeds a
// struct rb_node in its own object, walks from root->node comparing keys to
// find the empty link where a new node belongs, then calls rb_link_node()
// and rb_insert_color().  Lookups are plain binary-search loops written by
// the user.  Locking is the user's job as well.
//
// Leaves are null pointers; the root is always black, a red node never has
// a red child, and every root-to-leaf path crosses the same number of black
// nodes, so the height stays below 2*log2(n+1).

#define RB_RED   0
#define RB_BLACK 1

struct rb_node {
  struct rb_node *parent;
  struct rb_node *left;
  struct rb_node *right;
  int color;
};

struct rb_root {
  struct rb_node *node;
};

#define RB_ROOT ((struct rb_root){ 0 })

// The object that contains rb_node `ptr` as its field `member`.
#define rb_entry(ptr, type, member) \
  ((type *)((char *)(ptr) - (uint64)&((type *)0)->member))

static inline void
rb_link_node(struct rb_node *node, struct rb_node *parent,
             struct rb_node **link)
{
  node->parent = parent;
  node->left = node->right = 0;
  node->color = RB_RED;
  *link = node;
}

void rb_insert_color(struct rb_node *node, struct rb_root *root);
void rb_erase(struct rb_node *node, struct rb_root *root);
struct rb_node *rb_first(struct rb_root *root);
struct rb_node *rb_next(struct rb_node *node);

#endif
