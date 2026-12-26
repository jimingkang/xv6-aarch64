// Red-black tree rebalancing (see include/kernel/rbtree.h).
//
// The algorithms are the textbook ones (Cormen et al., chapter 13) with
// null pointers for leaves, so erase carries the parent of the possibly
// null node that took the removed node's place.

#include <kernel/types.h>
#include <kernel/rbtree.h>

static int
is_black(struct rb_node *n)
{
  return n == 0 || n->color == RB_BLACK;
}

// Point whatever referred to old (its parent's link or the root) at new.
static void
replace_child(struct rb_root *root, struct rb_node *parent,
              struct rb_node *old, struct rb_node *new)
{
  if(parent == 0)
    root->node = new;
  else if(parent->left == old)
    parent->left = new;
  else
    parent->right = new;
}

/*
 *      x              y
 *     / \            / \
 *    a   y    ->    x   c
 *       / \        / \
 *      b   c      a   b
 */
static void
rotate_left(struct rb_root *root, struct rb_node *x)
{
  struct rb_node *y = x->right;

  x->right = y->left;
  if(y->left)
    y->left->parent = x;
  y->parent = x->parent;
  replace_child(root, x->parent, x, y);
  y->left = x;
  x->parent = y;
}

static void
rotate_right(struct rb_root *root, struct rb_node *x)
{
  struct rb_node *y = x->left;

  x->left = y->right;
  if(y->right)
    y->right->parent = x;
  y->parent = x->parent;
  replace_child(root, x->parent, x, y);
  y->right = x;
  x->parent = y;
}

// node was just linked in red by rb_link_node(); repair a red parent.
void
rb_insert_color(struct rb_node *node, struct rb_root *root)
{
  struct rb_node *parent, *gparent, *uncle;

  while((parent = node->parent) != 0 && parent->color == RB_RED){
    // A red parent is never the root, so the grandparent exists.
    gparent = parent->parent;
    if(parent == gparent->left){
      uncle = gparent->right;
      if(!is_black(uncle)){
        // Case 1: recolour and move the problem two levels up.
        parent->color = RB_BLACK;
        uncle->color = RB_BLACK;
        gparent->color = RB_RED;
        node = gparent;
        continue;
      }
      if(node == parent->right){
        // Case 2: turn the inner child into an outer one.
        rotate_left(root, parent);
        node = parent;
        parent = node->parent;
      }
      // Case 3: one rotation at the grandparent finishes the job.
      parent->color = RB_BLACK;
      gparent->color = RB_RED;
      rotate_right(root, gparent);
    } else {
      uncle = gparent->left;
      if(!is_black(uncle)){
        parent->color = RB_BLACK;
        uncle->color = RB_BLACK;
        gparent->color = RB_RED;
        node = gparent;
        continue;
      }
      if(node == parent->left){
        rotate_right(root, parent);
        node = parent;
        parent = node->parent;
      }
      parent->color = RB_BLACK;
      gparent->color = RB_RED;
      rotate_left(root, gparent);
    }
  }
  root->node->color = RB_BLACK;
}

// A black node was removed above x (possibly null), whose parent is
// parent: the paths through x are one black node short.
static void
erase_color(struct rb_root *root, struct rb_node *x, struct rb_node *parent)
{
  struct rb_node *w;

  while(x != root->node && is_black(x)){
    if(x == parent->left){
      w = parent->right;              // never null: it carries the extra black
      if(w->color == RB_RED){
        w->color = RB_BLACK;
        parent->color = RB_RED;
        rotate_left(root, parent);
        w = parent->right;
      }
      if(is_black(w->left) && is_black(w->right)){
        w->color = RB_RED;
        x = parent;
        parent = x->parent;
      } else {
        if(is_black(w->right)){
          w->left->color = RB_BLACK;
          w->color = RB_RED;
          rotate_right(root, w);
          w = parent->right;
        }
        w->color = parent->color;
        parent->color = RB_BLACK;
        w->right->color = RB_BLACK;
        rotate_left(root, parent);
        x = root->node;
      }
    } else {
      w = parent->left;
      if(w->color == RB_RED){
        w->color = RB_BLACK;
        parent->color = RB_RED;
        rotate_right(root, parent);
        w = parent->left;
      }
      if(is_black(w->left) && is_black(w->right)){
        w->color = RB_RED;
        x = parent;
        parent = x->parent;
      } else {
        if(is_black(w->left)){
          w->right->color = RB_BLACK;
          w->color = RB_RED;
          rotate_left(root, w);
          w = parent->left;
        }
        w->color = parent->color;
        parent->color = RB_BLACK;
        w->left->color = RB_BLACK;
        rotate_right(root, parent);
        x = root->node;
      }
    }
  }
  if(x)
    x->color = RB_BLACK;
}

void
rb_erase(struct rb_node *z, struct rb_root *root)
{
  struct rb_node *y = z, *x, *xparent;
  int removed_color = y->color;

  if(z->left == 0){
    x = z->right;
    xparent = z->parent;
    replace_child(root, z->parent, z, x);
    if(x)
      x->parent = z->parent;
  } else if(z->right == 0){
    x = z->left;
    xparent = z->parent;
    replace_child(root, z->parent, z, x);
    x->parent = z->parent;
  } else {
    // Two children: z's in-order successor y (no left child) takes z's
    // place and colour; the colour actually lost is y's.
    y = z->right;
    while(y->left)
      y = y->left;
    removed_color = y->color;
    x = y->right;
    if(y->parent == z){
      xparent = y;
    } else {
      xparent = y->parent;
      replace_child(root, y->parent, y, x);
      if(x)
        x->parent = y->parent;
      y->right = z->right;
      y->right->parent = y;
    }
    replace_child(root, z->parent, z, y);
    y->parent = z->parent;
    y->left = z->left;
    y->left->parent = y;
    y->color = z->color;
  }
  z->parent = z->left = z->right = 0;
  if(removed_color == RB_BLACK)
    erase_color(root, x, xparent);
}

struct rb_node*
rb_first(struct rb_root *root)
{
  struct rb_node *n = root->node;

  if(n == 0)
    return 0;
  while(n->left)
    n = n->left;
  return n;
}

struct rb_node*
rb_next(struct rb_node *node)
{
  struct rb_node *parent;

  if(node->right){
    node = node->right;
    while(node->left)
      node = node->left;
    return node;
  }
  while((parent = node->parent) != 0 && node == parent->right)
    node = parent;
  return parent;
}
