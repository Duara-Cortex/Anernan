// Command schemacheck runs the Go schema parity check on a directory.
package main

import (
	"errors"
	"fmt"
	"os"

	"github.com/rasJacobCharles/Anernan/schema"
)

func main() {
	if len(os.Args) > 2 {
		fmt.Fprintln(os.Stderr, "usage: schemacheck [dir]")
		os.Exit(1)
	}

	dir := "schema"
	if len(os.Args) == 2 {
		dir = os.Args[1]
	}

	err := schema.CheckWriter(dir, os.Stdout)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			fmt.Fprintf(os.Stderr, "error: schema directory does not exist: %s\n", dir)
			os.Exit(2)
		}
		os.Exit(1)
	}
}
